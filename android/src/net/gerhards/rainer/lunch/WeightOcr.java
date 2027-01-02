package net.gerhards.rainer.lunch;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.function.Consumer;

/** Run the same image-only recognizer as the web app, without network or a native bridge. */
final class WeightOcr {
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable timeout = () -> complete("");
    private WebView engine;
    private Consumer<String> result;

    static String script(Context context) throws IOException {
        try (InputStream input = context.getAssets().open("weight-ocr.js");
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            for (int n; (n = input.read(buffer)) != -1;) output.write(buffer, 0, n);
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    void start(Context context, byte[] jpeg, String script, int zoom, Consumer<String> result) {
        this.result = result;
        try {
            engine = new WebView(context);
            engine.getSettings().setJavaScriptEnabled(true);
            engine.getSettings().setBlockNetworkLoads(true);
            engine.getSettings().setAllowFileAccess(false);
            engine.getSettings().setAllowContentAccess(false);
            engine.setWebViewClient(new WebViewClient() {
                @Override public void onPageFinished(WebView view, String url) {
                    if (view != engine) return;
                    view.evaluateJavascript(script + "\n;(() => {"
                            + "const image = document.getElementById('photo');"
                            + "const canvas = document.createElement('canvas');"
                            + "const width = image.naturalWidth / " + zoom + ";"
                            + "const height = image.naturalHeight / " + zoom + ";"
                            + "const scale = Math.min(1, 1600 / Math.max(width, height));"
                            + "canvas.width = Math.round(width * scale);"
                            + "canvas.height = Math.round(height * scale);"
                            + "const ctx = canvas.getContext('2d', {willReadFrequently:true});"
                            + "const left = (image.naturalWidth - width) / 2;"
                            + "const top = (image.naturalHeight - height) / 2;"
                            + "ctx.drawImage(image, left, top,"
                            + "width, height, 0, 0, canvas.width, canvas.height);"
                            + "const result = globalThis.analyzeWeight(ctx.getImageData(0, 0, canvas.width, canvas.height));"
                            + "if(result.crop){"
                            + "const [x,y,w,h] = result.crop;"
                            + "const sx = width/canvas.width, sy = height/canvas.height;"
                            + "const x1 = Math.floor(left + x*sx), y1 = Math.floor(top + y*sy);"
                            + "const x2 = Math.min(image.naturalWidth, Math.ceil(left + (x+w)*sx));"
                            + "const y2 = Math.min(image.naturalHeight, Math.ceil(top + (y+h)*sy));"
                            + "result.crop = [x1,y1,x2-x1,y2-y1];}"
                            + "return result;"
                            + "})()", value -> complete(value == null ? "" : value));
                }

                @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                    complete("");
                    return true;
                }
            });
            main.postDelayed(timeout, 8000);
            String image = Base64.encodeToString(jpeg, Base64.NO_WRAP);
            engine.loadDataWithBaseURL(null, "<!doctype html><img id='photo' src='data:image/jpeg;base64,"
                    + image + "'>", "text/html", "UTF-8", null);
        } catch (RuntimeException unavailable) {
            complete("");
        }
    }

    void close() {
        main.removeCallbacks(timeout);
        result = null;
        if (engine != null) {
            WebView view = engine;
            engine = null;
            view.destroy();
        }
    }

    private void complete(String value) {
        Consumer<String> callback = result;
        close();
        if (callback != null) callback.accept(value);
    }
}
