package net.gerhards.rainer.lunch;

import android.content.ClipData;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.MediaStore;
import android.util.Base64;
import android.widget.ImageView;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.util.UUID;

public final class Photo {
    private static final String AUTHORITY_SUFFIX = ".capture";
    private static final int MAX_SIDE = 2048;
    private static final int MAX_JPEG = 600_000;
    private static final int MAX_WATER_JPEG = 8 * 1024 * 1024;

    private Photo() {}

    static String captureName() {
        return UUID.randomUUID().toString() + ".jpg";
    }

    static Intent cameraIntent(Context context, String name) {
        Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        String authority = context.getPackageName() + AUTHORITY_SUFFIX;
        if (context.getPackageManager().resolveContentProvider(authority, 0) != null) {
            setCameraOutput(context, camera, name, "Mittagessenfoto");
        }
        return camera;
    }

    static Intent waterCameraIntent(Context context, String name) {
        Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        setCameraOutput(context, camera, name, "Wasserzählerfoto");
        return camera;
    }

    private static void setCameraOutput(Context context, Intent camera, String name, String label) {
        Uri output = captureUri(context, name);
        camera.putExtra(MediaStore.EXTRA_OUTPUT, output);
        camera.setClipData(ClipData.newRawUri(label, output));
        camera.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
    }

    static String fromCamera(Context context, String name, Intent response) throws IOException {
        File capture = captureFile(context, name);
        if (capture != null && capture.isFile() && capture.length() > 0) {
            return base64(fromSource(() -> new FileInputStream(capture), MAX_JPEG));
        }
        if (response != null && response.getExtras() != null
                && response.getExtras().get("data") instanceof Bitmap) {
            return base64(encode((Bitmap) response.getExtras().get("data"), MAX_JPEG));
        }
        throw new IOException("Kein Kamerafoto verfügbar.");
    }

    static byte[] waterCameraJpeg(Context context, String name) throws IOException {
        File capture = captureFile(context, name);
        if (capture == null || !capture.isFile() || capture.length() == 0) {
            throw new IOException("Kein Kamerafoto verfügbar.");
        }
        // Preserve the camera JPEG (including orientation) whenever it fits.
        if (capture.length() <= MAX_WATER_JPEG) return java.nio.file.Files.readAllBytes(capture.toPath());
        return fromSource(() -> new FileInputStream(capture), MAX_WATER_JPEG);
    }

    static Bitmap waterPreview(byte[] jpeg) throws IOException {
        BitmapFactory.Options options=new BitmapFactory.Options();
        options.inJustDecodeBounds=true;
        BitmapFactory.decodeByteArray(jpeg,0,jpeg.length,options);
        options.inSampleSize=1;
        while (Math.max(options.outWidth,options.outHeight)/options.inSampleSize>2048) options.inSampleSize*=2;
        options.inJustDecodeBounds=false;
        Bitmap bitmap=BitmapFactory.decodeByteArray(jpeg,0,jpeg.length,options);
        if (bitmap==null) throw new IOException("Ungültiges Foto.");
        try (InputStream input=new java.io.ByteArrayInputStream(jpeg)) {
            return orient(bitmap,new ExifInterface(input).getAttributeInt(ExifInterface.TAG_ORIENTATION,1));
        } catch (IOException ignored) { return bitmap; }
    }

    static byte[] weightCameraJpeg(Context context, String name) throws IOException {
        File capture = captureFile(context, name);
        if (capture == null) throw new IOException("Kein Kamerafoto verfügbar.");
        return fromSource(() -> new FileInputStream(capture), MAX_JPEG);
    }

    static String fromDocument(Context context, Uri uri) throws IOException {
        if (uri == null) throw new IOException("Kein Foto ausgewählt.");
        return base64(fromSource(() -> context.getContentResolver().openInputStream(uri), MAX_JPEG));
    }

    private static String base64(byte[] jpeg) {
        return Base64.encodeToString(jpeg, Base64.NO_WRAP);
    }

    static void clearCapture(Context context, String name) {
        File capture = captureFile(context, name);
        if (capture != null) {
            context.revokeUriPermission(captureUri(context, name),
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            capture.delete();
        }
    }

    static boolean show(ImageView image, String encoded) {
        image.setImageDrawable(null);
        if (encoded == null || encoded.isEmpty()) return false;
        try {
            byte[] raw = Base64.decode(encoded, Base64.NO_WRAP);
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inSampleSize = 2;
            Bitmap bitmap = BitmapFactory.decodeByteArray(raw, 0, raw.length, options);
            if (bitmap == null) return false;
            image.setImageBitmap(bitmap);
            return true;
        } catch (IllegalArgumentException invalidBase64) {
            return false;
        }
    }

    private interface Source {
        InputStream open() throws IOException;
    }

    private static byte[] fromSource(Source source, int maxBytes) throws IOException {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        try (InputStream input = source.open()) {
            BitmapFactory.decodeStream(input, null, options);
        }
        int side = Math.max(options.outWidth, options.outHeight);
        if (options.outWidth < 1 || options.outHeight < 1) throw new IOException("Ungültiges Foto.");
        int orientation = ExifInterface.ORIENTATION_NORMAL;
        try (InputStream input = source.open()) {
            if (input != null) {
                ExifInterface exif = new ExifInterface(input);
                orientation = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, orientation);
            }
        } catch (IOException ignored) {
            // Formats without readable EXIF retain their original orientation.
        }
        options.inSampleSize = 1;
        while (side / options.inSampleSize >= 2 * MAX_SIDE) options.inSampleSize *= 2;
        options.inJustDecodeBounds = false;
        try (InputStream input = source.open()) {
            Bitmap decoded = BitmapFactory.decodeStream(input, null, options);
            if (decoded == null) throw new IOException("Ungültiges Foto.");
            Bitmap scaled = decoded;
            Bitmap oriented = null;
            try {
                scaled = resize(decoded, MAX_SIDE);
                if (scaled != decoded) decoded.recycle();
                oriented = orient(scaled, orientation);
                return encode(oriented, maxBytes);
            } finally {
                if (oriented != null && oriented != scaled) oriented.recycle();
                scaled.recycle();
            }
        }
    }

    static Bitmap orient(Bitmap bitmap, int orientation) {
        Matrix matrix = new Matrix();
        switch (orientation) {
            case ExifInterface.ORIENTATION_FLIP_HORIZONTAL:
                matrix.setScale(-1, 1);
                break;
            case ExifInterface.ORIENTATION_ROTATE_180:
                matrix.setRotate(180);
                break;
            case ExifInterface.ORIENTATION_FLIP_VERTICAL:
                matrix.setScale(1, -1);
                break;
            case ExifInterface.ORIENTATION_TRANSPOSE:
                matrix.setRotate(90);
                matrix.postScale(-1, 1);
                break;
            case ExifInterface.ORIENTATION_ROTATE_90:
                matrix.setRotate(90);
                break;
            case ExifInterface.ORIENTATION_TRANSVERSE:
                matrix.setRotate(-90);
                matrix.postScale(-1, 1);
                break;
            case ExifInterface.ORIENTATION_ROTATE_270:
                matrix.setRotate(-90);
                break;
            default:
                return bitmap;
        }
        return Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, true);
    }

    private static byte[] encode(Bitmap source, int maxBytes) throws IOException {
        Bitmap bitmap = resize(source, MAX_SIDE);
        try {
            int side = MAX_SIDE;
            while (side >= 320) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                for (int quality = 88; quality >= 58; quality -= 10) {
                    bytes.reset();
                    if (bitmap.compress(Bitmap.CompressFormat.JPEG, quality, bytes)
                            && bytes.size() <= maxBytes) {
                        return bytes.toByteArray();
                    }
                }
                side = side * 4 / 5;
                Bitmap smaller = resize(bitmap, side);
                if (bitmap != source && bitmap != smaller) bitmap.recycle();
                bitmap = smaller;
            }
        } finally {
            if (bitmap != source) bitmap.recycle();
        }
        throw new IOException("Das Foto konnte nicht verkleinert werden.");
    }

    private static Bitmap resize(Bitmap bitmap, int maxSide) {
        int side = Math.max(bitmap.getWidth(), bitmap.getHeight());
        if (side <= maxSide) return bitmap;
        float ratio = (float) maxSide / side;
        return Bitmap.createScaledBitmap(bitmap, Math.max(1, Math.round(bitmap.getWidth() * ratio)),
                Math.max(1, Math.round(bitmap.getHeight() * ratio)), true);
    }

    private static Uri captureUri(Context context, String name) {
        return new Uri.Builder().scheme("content").authority(context.getPackageName() + AUTHORITY_SUFFIX)
                .appendPath(name).build();
    }

    static File captureFile(Context context, String name) {
        if (name == null || !name.matches("[a-f0-9-]{36}\\.jpg")) return null;
        return new File(context.getCacheDir(), name);
    }

    public static final class CaptureProvider extends ContentProvider {
        @Override public boolean onCreate() {
            return true;
        }

        @Override public String getType(Uri uri) {
            return "image/jpeg";
        }

        @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
            File file = captureFile(getContext(), uri.getLastPathSegment());
            if (file == null || uri.getPathSegments().size() != 1) {
                throw new FileNotFoundException("Unbekanntes Foto.");
            }
            return ParcelFileDescriptor.open(file, ParcelFileDescriptor.parseMode(mode));
        }

        @Override public Cursor query(Uri uri, String[] projection, String selection,
                String[] args, String order) {
            return null;
        }

        @Override public Uri insert(Uri uri, ContentValues values) {
            throw new UnsupportedOperationException();
        }

        @Override public int delete(Uri uri, String selection, String[] args) {
            throw new UnsupportedOperationException();
        }

        @Override public int update(Uri uri, ContentValues values, String selection, String[] args) {
            throw new UnsupportedOperationException();
        }
    }
}
