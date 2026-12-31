package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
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

import java.util.HashSet;
import java.util.Set;
import java.util.WeakHashMap;

/** Covers the app UI until Android verifies the person using it. */
abstract class ProtectedActivity extends Activity {
    private static final String TITLE = "Family entsperren";
    private static final int CONFIRM_DEVICE = 9821;
    private static final int NO_TASK = -1;
    private static final Set<ProtectedActivity> activities = new HashSet<>();
    private static int unlockedTask = NO_TASK;
    private static boolean watchingScreen;

    private final WeakHashMap<Dialog, Boolean> dialogs = new WeakHashMap<>();
    private KeyguardManager keyguard;
    private int task = NO_TASK;
    private boolean started, resumed, showingContent, offerPrompt = true;
    private boolean confirmingCredential, confirmationReceived;
    private CancellationSignal biometric;
    private View content, cover;
    private TextView instruction, feedback;
    private Button unlock;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        task = getTaskId();
        keyguard = getSystemService(KeyguardManager.class);
        activities.add(this);
        if (!watchingScreen) {
            Context application = getApplicationContext();
            IntentFilter filter = new IntentFilter(Intent.ACTION_SCREEN_OFF);
            BroadcastReceiver screen = new BroadcastReceiver() {
                @Override public void onReceive(Context context, Intent intent) {
                    if (Intent.ACTION_SCREEN_OFF.equals(intent.getAction())) lockScreen();
                }
            };
            if (Build.VERSION.SDK_INT >= 33) {
                application.registerReceiver(screen, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                application.registerReceiver(screen, filter);
            }
            watchingScreen = true;
        }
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

    @Override protected void onStart() {
        super.onStart();
        started = true;
        updateCover();
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        if (!hasDeviceCredential()) lockTask(task);
        updateCover();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) offerAuthentication();
    }

    @Override protected void onPostResume() {
        super.onPostResume();
        if (cover != null) cover.post(this::offerAuthentication);
    }

    private void offerAuthentication() {
        if (!hasWindowFocus() || !resumed || isFinishing() || cover == null) return;
        if (confirmationReceived) {
            acceptConfirmation();
        } else if (offerPrompt && !isAppUnlocked() && hasDeviceCredential()) {
            authenticate();
        }
    }

    @Override protected void onPause() {
        resumed = false;
        super.onPause();
    }

    @Override protected void onStop() {
        started = false;
        // Android starts the next activity in the same task before stopping this one.
        for (ProtectedActivity activity : activities) {
            if (activity.task == task && activity.started) {
                super.onStop();
                return;
            }
        }
        lockTask(task);
        super.onStop();
    }

    @Override protected void onDestroy() {
        activities.remove(this);
        cancelAuthentication();
        super.onDestroy();
    }

    @Override protected void onUserLeaveHint() {
        lockTask(task);
        cancelAuthentication();
        super.onUserLeaveHint();
    }

    @Override public void startActivityForResult(Intent intent, int request, Bundle options) {
        // Normal in-app navigation stays inside the same unlocked task.
        if (intent.getComponent() != null
                && getPackageName().equals(intent.getComponent().getPackageName())
                && (intent.getFlags() & Intent.FLAG_ACTIVITY_NEW_TASK) == 0) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NO_USER_ACTION);
        }
        super.startActivityForResult(intent, request, options);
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
        return task != NO_TASK && task == unlockedTask;
    }

    private static void lockTask(int task) {
        if (task == NO_TASK || unlockedTask != task) return;
        unlockedTask = NO_TASK;
        for (ProtectedActivity activity : activities) {
            if (activity.task == task) activity.updateCover();
        }
    }

    private static void lockScreen() {
        for (ProtectedActivity activity : activities) activity.cancelAuthentication();
        lockTask(unlockedTask);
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
            offerPrompt = true;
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
            feedback.setText("Öffne in den Android-Einstellungen den Bereich für die Displaysperre.");
        }
    }

    private void authenticate() {
        if (!resumed || !hasWindowFocus() || isAppUnlocked() || !hasDeviceCredential()
                || biometric != null || confirmingCredential) return;
        offerPrompt = false;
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
        lockTask(unlockedTask);
        unlockedTask = task;
        for (ProtectedActivity activity : activities) {
            if (activity.task == task) activity.updateCover();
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
