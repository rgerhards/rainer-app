package net.gerhards.rainer.lunch;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorMatrixColorFilter;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.media.ExifInterface;
import android.media.Image;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;

final class ReceiptImage {
    private static final int GRID = 96, MAX_SIDE = 3000;
    private static final Paint FILTER = grayPaint();

    static float[] bounds(Image image) {
        Image.Plane luma = image.getPlanes()[0];
        ByteBuffer data = luma.getBuffer();
        int[] values = new int[GRID * GRID];
        for (int y = 0; y < GRID; y++) {
            int row = y * image.getHeight() / GRID * luma.getRowStride();
            for (int x = 0; x < GRID; x++) {
                int column = x * image.getWidth() / GRID * luma.getPixelStride();
                values[y * GRID + x] = data.get(row + column) & 255;
            }
        }
        return paper(values);
    }

    private static float[] bounds(Bitmap image) {
        Bitmap sample = Bitmap.createScaledBitmap(image, GRID, GRID, true);
        int[] values = new int[GRID * GRID];
        sample.getPixels(values, 0, GRID, 0, 0, GRID, GRID);
        if (sample != image) sample.recycle();
        for (int i = 0; i < values.length; i++) {
            int color = values[i];
            values[i] = (54 * Color.red(color) + 183 * Color.green(color) + 19 * Color.blue(color)) / 256;
        }
        return paper(values);
    }

    /** Find a bright, centered paper component and approximate its four corners. */
    private static float[] paper(int[] values) {
        int[] border = new int[GRID * 4], center = new int[81];
        for (int i = 0; i < GRID; i++) {
            border[i] = values[i];
            border[GRID + i] = values[(GRID - 1) * GRID + i];
            border[GRID * 2 + i] = values[i * GRID];
            border[GRID * 3 + i] = values[i * GRID + GRID - 1];
        }
        int brightest = (GRID / 2) * GRID + GRID / 2;
        for (int i = 0; i < center.length; i++) {
            int index = (i / 9 + GRID / 2 - 4) * GRID + i % 9 + GRID / 2 - 4;
            center[i] = values[index];
            if (values[index] > values[brightest]) brightest = index;
        }
        java.util.Arrays.sort(border);
        java.util.Arrays.sort(center);
        int background = border[border.length * 3 / 4], white = center[center.length * 3 / 4];
        if (white < 85 || white - background < 27) return null;
        int threshold = background + (white - background) * 55 / 100;
        int[] seen = new int[values.length];
        int count = 1;
        seen[0] = brightest;
        values[brightest] = 0;
        int[] corners = {brightest, brightest, brightest, brightest};
        for (int i = 0; i < count; i++) {
            int index = seen[i];
            int x = index % GRID, y = index / GRID;
            if (x < 2 || x >= GRID - 2 || y < 2 || y >= GRID - 2) return null;
            if (x + y < corners[0] % GRID + corners[0] / GRID) corners[0] = index;
            if (x - y > corners[1] % GRID - corners[1] / GRID) corners[1] = index;
            if (x + y > corners[2] % GRID + corners[2] / GRID) corners[2] = index;
            if (x - y < corners[3] % GRID - corners[3] / GRID) corners[3] = index;
            count = visit(values, seen, count, index - 1, threshold);
            count = visit(values, seen, count, index + 1, threshold);
            count = visit(values, seen, count, index - GRID, threshold);
            count = visit(values, seen, count, index + GRID, threshold);
        }
        if (count < GRID * GRID / 14) return null;
        float[] quad = new float[8];
        for (int i = 0; i < 4; i++) {
            quad[2 * i] = (float) (corners[i] % GRID) / GRID;
            quad[2 * i + 1] = (float) (corners[i] / GRID) / GRID;
        }
        float twiceArea = 0;
        for (int i = 0; i < 4; i++) {
            int p = i * 2, next = (p + 2) % 8;
            if (distance(quad, p, next) < .085) return null;
            twiceArea += quad[p] * quad[next + 1] - quad[p + 1] * quad[next];
        }
        float coverage = count / (twiceArea * .5f * GRID * GRID);
        if (twiceArea <= 0 || coverage < .58f || coverage > 1.20f) return null;
        return quad;
    }

    private static int visit(int[] values, int[] seen, int count, int index, int threshold) {
        if (values[index] >= threshold) {
            seen[count++] = index;
            values[index] = 0;
        }
        return count;
    }

    static boolean stable(float[] previous, float[] current) {
        if (previous == null || current == null) return false;
        for (int i = 0; i < 8; i++) {
            if (Math.abs(previous[i] - current[i]) > .025) return false;
        }
        return true;
    }

    static boolean mayBeUnreadable(Bitmap image) {
        int width = image.getWidth(), height = image.getHeight();
        float scale = Math.min(1, 960f / Math.max(width, height));
        int w = Math.max(1, Math.round(width * scale)), h = Math.max(1, Math.round(height * scale));
        Bitmap sample = Bitmap.createScaledBitmap(image, w, h, true);
        int[] pixels = new int[w * h];
        sample.getPixels(pixels, 0, w, 0, 0, w, h);
        if (sample != image) sample.recycle();
        long edges = 0, details = 0;
        for (int y = h / 12 + 1; y < h - h / 12 - 1; y++) {
            for (int x = w / 12 + 1; x < w - w / 12 - 1; x++) {
                int index = y * w + x, center = pixels[index] & 255;
                int left = pixels[index - 1] & 255, right = pixels[index + 1] & 255;
                int above = pixels[index - w] & 255, below = pixels[index + w] & 255;
                edges += Math.abs(left - right) + Math.abs(above - below);
                details += Math.abs(center * 4 - left - right - above - below);
            }
        }
        return edges < (long) w * h || details * 5 < edges;
    }

    static byte[] optimize(byte[] jpeg) throws IOException {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, options);
        options.inSampleSize = 1;
        while (Math.max(options.outWidth, options.outHeight) / options.inSampleSize > 5000
                || (long) options.outWidth * options.outHeight / options.inSampleSize / options.inSampleSize > 9_000_000) {
            options.inSampleSize *= 2;
        }
        options.inJustDecodeBounds = false;
        int orientation = new ExifInterface(new ByteArrayInputStream(jpeg))
                .getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
        Bitmap source = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, options);
        if (source == null) throw new IOException("Ungültiges Kamerabild.");
        Bitmap upright = Photo.orient(source, orientation);
        if (upright != source) source.recycle();
        Bitmap optimized = null;
        try {
            optimized = transform(upright, bounds(upright));
            for (int quality = 87; quality >= 59; quality -= 7) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                optimized.compress(Bitmap.CompressFormat.JPEG, quality, out);
                if (out.size() > 0 && out.size() <= ReceiptQueue.MAX_JPEG) return out.toByteArray();
            }
            throw new IOException("Das optimierte Bild ist zu groß.");
        } finally {
            upright.recycle();
            if (optimized != null) optimized.recycle();
        }
    }

    private static Bitmap transform(Bitmap source, float[] quad) {
        int sourceWidth = source.getWidth(), sourceHeight = source.getHeight();
        if (quad == null) quad = new float[]{0, 0, 1, 0, 1, 1, 0, 1};
        // Include a small margin around the detected paper so edge text survives.
        float centerX = (quad[0] + quad[2] + quad[4] + quad[6]) / 4;
        float centerY = (quad[1] + quad[3] + quad[5] + quad[7]) / 4;
        for (int i = 0; i < 8; i += 2) {
            quad[i] = sourceWidth * pad(quad[i], centerX);
            quad[i + 1] = sourceHeight * pad(quad[i + 1], centerY);
        }
        float width = Math.max(distance(quad, 0, 2), distance(quad, 4, 6));
        float height = Math.max(distance(quad, 0, 6), distance(quad, 2, 4));
        float scale = Math.min(1, MAX_SIDE / Math.max(width, height));
        int w = Math.max(1, Math.round(width * scale)), h = Math.max(1, Math.round(height * scale));
        Matrix mapping = new Matrix();
        if (!mapping.setPolyToPoly(quad, 0, new float[]{0, 0, w, 0, w, h, 0, h}, 0, 4)) {
            return transform(source, null);
        }
        Bitmap result = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(result);
        canvas.drawColor(Color.WHITE);
        canvas.drawBitmap(source, mapping, FILTER);
        return result;
    }

    private static float pad(float value, float center) {
        return Math.max(0, Math.min(1, center + (value - center) * 1.045f));
    }

    private static float distance(float[] xy, int a, int b) {
        return (float) Math.hypot(xy[a] - xy[b], xy[a + 1] - xy[b + 1]);
    }

    private static Paint grayPaint() {
        Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
        paint.setColorFilter(new ColorMatrixColorFilter(new float[]{
                .226f, .767f, .077f, 0, -7,
                .226f, .767f, .077f, 0, -7,
                .226f, .767f, .077f, 0, -7,
                0, 0, 0, 1, 0
        }));
        return paint;
    }
}
