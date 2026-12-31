package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.HashSet;
import java.util.Set;
import java.util.WeakHashMap;

/** Covers the app UI after a manual lock until Android verifies the person using it. */
abstract class ProtectedActivity extends Activity {
    private static final String TITLE = "Family entsperren";
    private static final int CONFIRM_DEVICE = 9821;
    private static final String LOCKED = "locked";
    private static final Set<ProtectedActivity> activities = new HashSet<>();

    private final WeakHashMap<Dialog, Boolean> dialogs = new WeakHashMap<>();
    private KeyguardManager keyguard;
    private SharedPreferences lockState;
    private boolean resumed, showingContent;
    private boolean confirmingCredential, confirmationReceived;
    private CancellationSignal biometric;
    private View content, cover;
    private TextView instruction, feedback;
    private Button unlock;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        keyguard = getSystemService(KeyguardManager.class);
        lockState = getSharedPreferences("app_lock", MODE_PRIVATE);
        activities.add(this);
    }

    @Override public final void setContentView(View view) {
        content = view;
        cover = createCover();
        FrameLayout root = new FrameLayout(this);
        root.addView(content, new FrameLayout.LayoutParams(-1, -1));
        root.addView(cover, new FrameLayout.LayoutParams(-1, -1));
        updateCover();
        super.setContentView(root);
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        updateCover();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) acceptConfirmation();
    }

    @Override protected void onPostResume() {
        super.onPostResume();
        acceptConfirmation();
    }

    @Override protected void onPause() {
        resumed = false;
        super.onPause();
    }

    @Override protected void onDestroy() {
        activities.remove(this);
        cancelAuthentication();
        super.onDestroy();
    }

    @Override protected void onUserLeaveHint() {
        cancelAuthentication();
        super.onUserLeaveHint();
    }

    @Override public final void onBackPressed() {
        if (isAppUnlocked()) onUnlockedBackPressed();
        else moveTaskToBack(true);
    }

    protected void onUnlockedBackPressed() {
        super.onBackPressed();
    }

    protected void onAppAccessChanged(boolean allowed) {}

    final boolean isAppUnlocked() {
        return !lockState.getBoolean(LOCKED, false);
    }

    final void lockApp() {
        if (!isAppUnlocked()) return;
        if (!hasDeviceCredential()) {
            secureDialog().setTitle("Gerätesperre einrichten")
                    .setMessage("Zum Sperren der App brauchst du eine Android-PIN, ein Muster oder ein Passwort.")
                    .setNegativeButton("Abbrechen", null)
                    .setPositiveButton("Einstellungen öffnen", (dialog, button) -> openSecuritySettings())
                    .show();
        } else if (!saveLock(true)) {
            Toast.makeText(this, "Die App-Sperre konnte nicht gespeichert werden.", Toast.LENGTH_LONG).show();
        }
    }

    private boolean saveLock(boolean locked) {
        if (!lockState.edit().putBoolean(LOCKED, locked).commit()) {
            lockState.edit().putBoolean(LOCKED, !locked).apply();
            return false;
        }
        for (ProtectedActivity activity : activities) activity.cancelAuthentication();
        return true;
    }

    private boolean hasDeviceCredential() {
        return keyguard != null && keyguard.isDeviceSecure();
    }

    private View createCover() {
        AppStyle ui = new AppStyle(this);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(AppStyle.PAPER);
        scroll.setFillViewport(true);
        if (Build.VERSION.SDK_INT >= 35) {
            scroll.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets bars = insets.getInsets(
                        android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.displayCutout());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        FrameLayout outer = new FrameLayout(this);
        LinearLayout page = ui.column();
        page.setPadding(ui.dp(24), ui.dp(32), ui.dp(24), ui.dp(32));
        outer.addView(page, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER));
        scroll.addView(outer);
        TextView heading = ui.text("Family ist gesperrt", 30, AppStyle.INK, true);
        if (Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
        ui.add(page, heading, 0);
        instruction = ui.text("", 16, AppStyle.MUTED, false);
        ui.add(page, instruction, 12);
        unlock = ui.button("", true, view -> {
            if (hasDeviceCredential()) authenticate();
            else openSecuritySettings();
        });
        ui.add(page, unlock, 20);
        feedback = ui.text("", 15, AppStyle.MUTED, false);
        feedback.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(page, feedback, 12);
        return scroll;
    }

    private void updateCover() {
        if (cover == null) return;
        boolean allowed = isAppUnlocked();
        if (showingContent && !allowed) {
            feedback.setText("");
            hideKeyboard(content);
        }
        content.setVisibility(allowed ? View.VISIBLE : View.INVISIBLE);
        cover.setVisibility(allowed ? View.GONE : View.VISIBLE);
        for (Dialog dialog : dialogs.keySet()) {
            View decor = dialog.getWindow().getDecorView();
            if (decor.isAttachedToWindow()) {
                if (!allowed && decor.getVisibility() == View.VISIBLE) hideKeyboard(decor);
                decor.setVisibility(allowed ? View.VISIBLE : View.INVISIBLE);
            }
        }
        if (!allowed) {
            boolean secure = hasDeviceCredential();
            instruction.setText(secure
                    ? "Bestätige deine Identität mit Biometrie oder deiner Android-Gerätesperre."
                    : "Richte in Android eine PIN, ein Muster oder ein Passwort ein.");
            unlock.setText(secure ? "Entsperren" : "Sicherheitseinstellungen öffnen");
            unlock.setEnabled(biometric == null && !confirmingCredential);
        }
        if (allowed != showingContent) {
            showingContent = allowed;
            onAppAccessChanged(allowed);
        }
    }

    private void hideKeyboard(View view) {
        InputMethodManager keyboard = getSystemService(InputMethodManager.class);
        if (keyboard != null && view.getWindowToken() != null) {
            keyboard.hideSoftInputFromWindow(view.getWindowToken(), 0);
        }
    }

    final AlertDialog.Builder secureDialog() {
        return new AlertDialog.Builder(this) {
            @Override public AlertDialog create() {
                return protectDialog(super.create());
            }
        };
    }

    final <T extends Dialog> T protectDialog(T dialog) {
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        View decor = dialog.getWindow().getDecorView();
        dialogs.put(dialog, Boolean.TRUE);
        decor.addOnAttachStateChangeListener(new View.OnAttachStateChangeListener() {
            @Override public void onViewAttachedToWindow(View view) {
                view.setVisibility(isAppUnlocked() ? View.VISIBLE : View.INVISIBLE);
            }
            @Override public void onViewDetachedFromWindow(View view) {}
        });
        return dialog;
    }

    private void openSecuritySettings() {
        try {
            startActivity(new Intent(Settings.ACTION_SECURITY_SETTINGS));
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            String hint = "Öffne in den Android-Einstellungen den Bereich für die Displaysperre.";
            if (isAppUnlocked()) Toast.makeText(this, hint, Toast.LENGTH_LONG).show();
            else feedback.setText(hint);
        }
    }

    private void authenticate() {
        if (!resumed || !hasWindowFocus() || isAppUnlocked() || !hasDeviceCredential()
                || biometric != null || confirmingCredential) return;
        feedback.setText("");
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                runBiometricPrompt();
            } else {
                Intent confirm = keyguard.createConfirmDeviceCredentialIntent(TITLE,
                        "Bestätige deine Android-Gerätesperre.");
                if (confirm != null) {
                    confirmingCredential = true;
                    startActivityForResult(confirm.addFlags(Intent.FLAG_ACTIVITY_NO_USER_ACTION), CONFIRM_DEVICE);
                } else {
                    feedback.setText("Android konnte die Gerätesperre nicht bestätigen.");
                }
            }
        } catch (ActivityNotFoundException | SecurityException | IllegalArgumentException unavailable) {
            cancelAuthentication();
            feedback.setText("Die Android-Authentifizierung ist gerade nicht verfügbar.");
        }
        updateCover();
    }

    private void runBiometricPrompt() {
        CancellationSignal request = new CancellationSignal();
        biometric = request;
        new BiometricPrompt.Builder(this)
            .setTitle(TITLE)
            .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG
                    | BiometricManager.Authenticators.DEVICE_CREDENTIAL)
            .build().authenticate(request, getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
                @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                    if (biometric != request) return;
                    biometric = null;
                    confirmationReceived = true;
                    acceptConfirmation();
                    updateCover();
                }

                @Override public void onAuthenticationError(int code, CharSequence error) {
                    if (biometric != request) return;
                    biometric = null;
                    feedback.setText(code == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED
                            || code == BiometricPrompt.BIOMETRIC_ERROR_CANCELED
                            ? "Die App bleibt gesperrt." : error);
                    updateCover();
                }
            });
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != CONFIRM_DEVICE || !confirmingCredential) return;
        confirmingCredential = false;
        confirmationReceived = resultCode == RESULT_OK;
        if (!confirmationReceived) feedback.setText("Die App bleibt gesperrt.");
        acceptConfirmation();
        updateCover();
    }

    private void acceptConfirmation() {
        if (!confirmationReceived || !resumed || !hasWindowFocus() || isFinishing()) return;
        confirmationReceived = false;
        PowerManager power = getSystemService(PowerManager.class);
        if (!hasDeviceCredential() || keyguard.isDeviceLocked() || power == null || !power.isInteractive()) return;
        if (!isAppUnlocked() && !saveLock(false)) {
            feedback.setText("Die App konnte nicht entsperrt werden. Versuche es erneut.");
        }
    }

    private void cancelAuthentication() {
        CancellationSignal pending = biometric;
        biometric = null;
        confirmingCredential = false;
        confirmationReceived = false;
        if (pending != null) pending.cancel();
        updateCover();
    }
}
