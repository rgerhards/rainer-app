package net.gerhards.rainer.lunch;

import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.*;
import android.util.Size;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.util.Arrays;

/** Private rear camera preview. No light, sensor or camera session survives onPause. */
abstract class PrivateCamera extends ModuleActivity implements SurfaceHolder.Callback {
    private final Handler main=new Handler(Looper.getMainLooper());
    private SurfaceView view;
    private Button light, shutter;
    private TextView status;
    private boolean lit, flash, resumed, opening, capturing;
    private int rotation, generation;
    private CameraDevice device;
    private CameraCaptureSession session;
    private ImageReader reader;
    private ImageReader analysis;
    private boolean analysisUnavailable;
    private final Runnable timeout=()->fail("Die Kamera antwortet nicht.");

    abstract String hint();
    abstract void handleCapture(ByteBuffer data) throws IOException;
    boolean prepare() { return true; }
    boolean defaultLight() { return false; }
    String shutterLabel() { return "Aufnehmen"; }
    boolean documentScan() { return false; }
    boolean processingCapture() { return false; }
    void analyze(Image image) {}
    void manualCaptureOnly() {}
    void resetDetection() {}

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (isFinishing() || !prepare()
                || checkSelfPermission(android.Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED) {
            finish(); return;
        }
        AppStyle ui=new AppStyle(this);
        lit=state==null ? defaultLight() : state.getBoolean("lit");
        LinearLayout page=new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.BLACK);
        page.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),
                    i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());
            return i;
        });
        TextView hint=ui.text(hint(),16,Color.WHITE,false);
        hint.setPadding(24,16,24,16);
        page.addView(hint);
        FrameLayout frame=new FrameLayout(this);
        page.addView(frame,new LinearLayout.LayoutParams(-1,0,1));
        view=new SurfaceView(this);
        frame.addView(view,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        view.getHolder().addCallback(this);
        status = ui.text("", 17, Color.WHITE, true);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        status.setBackgroundColor(Color.BLACK);
        status.setPadding(ui.dp(12), ui.dp(8), ui.dp(12), ui.dp(8));
        frame.addView(status, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));
        light=ui.button("Fotolicht",false,v->{lit=!lit; resetDetection(); preview();});
        shutter=ui.button(shutterLabel(),true,v->shoot());
        shutter.setEnabled(false);
        light.setEnabled(false);
        page.addView(light);
        page.addView(shutter);
        page.addView(ui.button("Abbrechen",false,v->finish()));
        setContentView(page);
    }

    final void cameraStatus(String text) {
        if (status != null && !android.text.TextUtils.equals(status.getText(), text)) status.setText(text);
    }

    final String cameraStatus() { return status == null ? "" : status.getText().toString(); }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean("lit",lit);
    }
    @Override protected void onResume() { super.onResume(); resumed=true; open(); }
    @Override protected void onPause() { resumed=false; release(); super.onPause(); }
    @Override protected void onAppAccessChanged(boolean allowed) {
        if (allowed) open();
        else release();
    }
    public void surfaceCreated(SurfaceHolder h) { open(); }
    public void surfaceChanged(SurfaceHolder h,int format,int w,int height) {}
    public void surfaceDestroyed(SurfaceHolder h) { release(); }

    private void release() {
        generation++;
        main.removeCallbacks(timeout);
        if (session!=null) session.close();
        if (device!=null) device.close();
        if (reader!=null) reader.close();
        if (analysis!=null) analysis.close();
        session=null; device=null; reader=null;
        analysis=null;
        resetDetection();
        opening=false; capturing=false;
        if (shutter!=null) { shutter.setEnabled(false); light.setEnabled(false); }
    }

    final void fail(String message) {
        release();
        setResult(RESULT_CANCELED,new android.content.Intent().putExtra("error",message));
        finish();
    }

    private void open() {
        if (!resumed || !isAppUnlocked() || opening || processingCapture() || isFinishing()
                || view==null || !view.getHolder().getSurface().isValid()) return;
        opening=true;
        final int run=++generation;
        try {
            CameraManager manager=getSystemService(CameraManager.class);
            String id=null;
            CameraCharacteristics info=null;
            for (String candidate:manager.getCameraIdList()) {
                info=manager.getCameraCharacteristics(candidate);
                if (Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(info.get(CameraCharacteristics.LENS_FACING))) {
                    id=candidate; break;
                }
            }
            if (id==null) { fail("Keine Rückkamera verfügbar."); return; }
            flash=Boolean.TRUE.equals(info.get(CameraCharacteristics.FLASH_INFO_AVAILABLE));
            lit=lit && flash;
            int display=getWindowManager().getDefaultDisplay().getRotation()*90;
            rotation=(info.get(CameraCharacteristics.SENSOR_ORIENTATION)-display+360)%360;
            StreamConfigurationMap map=info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Size photo=null, preview=null;
            for (Size s:map.getOutputSizes(ImageFormat.JPEG)) {
                if (pixels(s)<=16000000 && (photo==null || pixels(s)>pixels(photo))) photo=s;
            }
            if (photo==null) { fail("Die Kamera bietet keine passende Bildgröße."); return; }
            for (Size s:map.getOutputSizes(SurfaceHolder.class)) {
                if (pixels(s)>1920*1080) continue;
                if (preview==null || score(s,photo)<score(preview,photo)) preview=s;
            }
            if (preview==null) { fail("Keine Kameravorschau verfügbar."); return; }
            SurfaceHolder holder=view.getHolder();
            holder.setFixedSize(preview.getWidth(),preview.getHeight());
            FrameLayout frame=(FrameLayout)view.getParent();
            double ratio=rotation%180==0 ? aspect(preview) : 1/aspect(preview);
            int w=Math.min(frame.getWidth(),(int)(frame.getHeight()*ratio));
            view.setLayoutParams(new FrameLayout.LayoutParams(w,(int)(w/ratio),Gravity.CENTER));
            reader=ImageReader.newInstance(photo.getWidth(),photo.getHeight(),ImageFormat.JPEG,2);
            reader.setOnImageAvailableListener(r->{ if (run==generation) save(r); },main);
            if (documentScan() && !analysisUnavailable) {
                Size sample=null;
                Size[] sizes=map.getOutputSizes(ImageFormat.YUV_420_888);
                if (sizes!=null) for (Size s:sizes) {
                    if (s.getWidth()>640 || s.getHeight()>480) continue;
                    if (sample==null || score(s,photo)<score(sample,photo)) sample=s;
                }
                if (sample != null) {
                    analysis=ImageReader.newInstance(sample.getWidth(),sample.getHeight(),ImageFormat.YUV_420_888,2);
                    analysis.setOnImageAvailableListener(r -> {
                        if (run!=generation) return;
                        try (Image image = r.acquireLatestImage()) {
                            if (image != null && session != null && !capturing) analyze(image);
                        }
                    }, main);
                } else manualCaptureOnly();
            }
            main.postDelayed(timeout,12000);
            manager.openCamera(id,new CameraDevice.StateCallback() {
                public void onOpened(CameraDevice camera) {
                    if (run!=generation) { camera.close(); return; }
                    device=camera;
                    try {
                        java.util.List<Surface> outputs=new java.util.ArrayList<>(
                                Arrays.asList(holder.getSurface(),reader.getSurface()));
                        if (analysis != null) outputs.add(analysis.getSurface());
                        camera.createCaptureSession(outputs,
                            new CameraCaptureSession.StateCallback() {
                                public void onConfigured(CameraCaptureSession s) {
                                    if (run!=generation) { s.close(); return; }
                                    session=s;
                                    main.removeCallbacks(timeout);
                                    preview();
                                }
                                public void onConfigureFailed(CameraCaptureSession s) {
                                    if (run==generation) retryWithoutAnalysis("Kameravorschau fehlgeschlagen.");
                                }
                            },main);
                    } catch (CameraAccessException | RuntimeException e) {
                        retryWithoutAnalysis("Kameravorschau nicht verfügbar.");
                    }
                }
                public void onDisconnected(CameraDevice c) { c.close(); if (run==generation) fail("Kamera getrennt."); }
                public void onError(CameraDevice c,int error) { onDisconnected(c); }
            },main);
        } catch (CameraAccessException | RuntimeException e) { fail("Rückkamera momentan nicht verfügbar."); }
    }

    private void retryWithoutAnalysis(String failure) {
        if (analysis == null) { fail(failure); return; }
        analysisUnavailable = true;
        release();
        manualCaptureOnly();
        main.post(this::open);
    }

    private static long pixels(Size s) { return (long)s.getWidth()*s.getHeight(); }
    private static double aspect(Size s) { return (double)s.getWidth()/s.getHeight(); }
    private static double score(Size s,Size photo) { return Math.abs(aspect(s)-aspect(photo))*100 - pixels(s)/2000000.0; }

    private CaptureRequest request(boolean still) throws CameraAccessException {
        CaptureRequest.Builder b=device.createCaptureRequest(still?CameraDevice.TEMPLATE_STILL_CAPTURE:CameraDevice.TEMPLATE_PREVIEW);
        b.addTarget(still?reader.getSurface():view.getHolder().getSurface());
        if (!still && analysis != null) b.addTarget(analysis.getSurface());
        b.set(CaptureRequest.CONTROL_AE_MODE,CaptureRequest.CONTROL_AE_MODE_ON);
        if (flash) b.set(CaptureRequest.FLASH_MODE,lit?CaptureRequest.FLASH_MODE_TORCH:CaptureRequest.FLASH_MODE_OFF);
        if (still) {
            b.set(CaptureRequest.JPEG_ORIENTATION,rotation);
            b.set(CaptureRequest.JPEG_QUALITY,(byte)94);
        }
        return b.build();
    }
    private void preview() {
        try {
            session.setRepeatingRequest(request(false),null,main);
            light.setText(!flash?"Kein Fotolicht verfügbar":lit?"Fotolicht ausschalten":"Fotolicht einschalten");
            light.setEnabled(flash);
            shutter.setEnabled(true);
        } catch (CameraAccessException | RuntimeException e) { retryWithoutAnalysis("Kameravorschau nicht verfügbar."); }
    }
    final void shoot() {
        if (capturing || session==null) return;
        capturing=true;
        shutter.setEnabled(false);
        light.setEnabled(false);
        try {
            main.postDelayed(timeout,10000);
            session.capture(request(true),null,main);
        } catch (CameraAccessException | RuntimeException e) { fail("Aufnahme fehlgeschlagen."); }
    }
    private void save(ImageReader source) {
        try (Image image=source.acquireNextImage()) {
            if (image==null) return;
            main.removeCallbacks(timeout);
            handleCapture(image.getPlanes()[0].getBuffer());
        } catch (IOException | RuntimeException e) { fail("Foto konnte nicht gesichert werden."); return; }
    }

    final void successful() {
        setResult(RESULT_OK);
        finish();
    }
}
