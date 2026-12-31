package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.content.Context;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

final class Vehicles {
    static final int PERMISSION_REQUEST = 66;

    static boolean owns(Context context, String tag) {
        if (tag == null) return false;
        try {
            VehicleStore state=VehicleStore.read(new Store(context));
            return state.local.containsKey(tag) && (state.remote==null || state.remote.containsKey(tag));
        } catch (Exception unavailable) {
            return false;
        }
    }

    static boolean hasAny(Context context) {
        try {
            return !VehicleStore.read(new Store(context)).local.isEmpty();
        } catch (Exception unavailable) {
            return false;
        }
    }

    static void changed(Context context, Set<String> previouslySelected) {
        for (String tag : previouslySelected)
            if (!owns(context, tag)) AdaptiveTrack.connection(tag, false);
        Tracking.bluetoothLogChanged();
    }

    private static final class Choice {
        final String tag, deviceName, savedName;
        final boolean bonded;
        CheckBox selected;
        EditText name;

        Choice(String tag, String deviceName, String savedName, boolean bonded) {
            this.tag = tag;
            this.deviceName = deviceName;
            this.savedName = savedName;
            this.bonded = bonded;
        }

        void show(Activity activity, AppStyle style, LinearLayout body) {
            selected = new CheckBox(activity);
            selected.setText(bonded ? deviceName : savedName + " (auf diesem Gerät nicht gekoppelt)");
            selected.setMinHeight(style.dp(48));
            selected.setChecked(savedName != null);
            style.add(body, selected, 8);
            name = new EditText(activity);
            name.setSingleLine(true);
            name.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
            name.setFilters(new InputFilter[] { new InputFilter.LengthFilter(VehicleStore.NAME_LENGTH) });
            name.setHint("Bezeichnung");
            name.setContentDescription("Bezeichnung für " + (bonded ? deviceName : savedName));
            name.setText(savedName);
            style.add(body, name, 0);
            TextView code = new TextView(activity);
            code.setText("Bluetooth-Kennung " + tag);
            code.setTextIsSelectable(true);
            style.add(body, code, 0);
            name.setVisibility(selected.isChecked() ? View.VISIBLE : View.GONE);
            code.setVisibility(name.getVisibility());
            selected.setOnCheckedChangeListener((button, checked) -> {
                name.setVisibility(checked ? View.VISIBLE : View.GONE);
                code.setVisibility(name.getVisibility());
            });
        }
    }

    static void open(ProtectedActivity activity) {
        boolean allowed = BluetoothDiagnostics.allowed(activity);
        Store store;
        VehicleStore state;
        try {
            store = new Store(activity);
            state = VehicleStore.read(store);
        } catch (Exception unavailable) {
            showError(activity, "Fahrzeuge konnten nicht geladen werden.");
            return;
        }
        if (state.remote != null) {
            conflict(activity, store, state);
            return;
        }
        List<Choice> choices = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        if (allowed) {
            try {
                BluetoothManager manager = activity.getSystemService(BluetoothManager.class);
                BluetoothAdapter adapter = manager == null ? null : manager.getAdapter();
                if (adapter != null) for (BluetoothDevice device : adapter.getBondedDevices()) {
                    String tag = BluetoothDiagnostics.tag(device);
                    if (tag == null || !seen.add(tag)) continue;
                    String name = device.getName();
                    choices.add(new Choice(tag, name == null || name.trim().isEmpty() ? "Bluetooth-Gerät" : name,
                        state.local.get(tag), true));
                }
            } catch (Exception unavailable) {
                showError(activity, "Gekoppelte Bluetooth-Geräte konnten nicht geladen werden.");
            }
        }
        boolean bondedDevices = !choices.isEmpty();
        choices.sort(Comparator.comparing(choice -> choice.deviceName, String.CASE_INSENSITIVE_ORDER));
        for (Map.Entry<String,String> vehicle : state.local.entrySet()) {
            if (!seen.contains(vehicle.getKey()))
                choices.add(new Choice(vehicle.getKey(), "", vehicle.getValue(), false));
        }

        AppStyle style = new AppStyle(activity);
        LinearLayout body = style.column();
        body.setPadding(style.dp(24), style.dp(8), style.dp(24), style.dp(16));
        body.setFocusableInTouchMode(true);
        body.requestFocus();
        TextView intro = new TextView(activity);
        intro.setText("Wähle deine Fahrzeuge aus. Die App gleicht die Bezeichnung und Bluetooth-Kennung der ausgewählten Fahrzeuge mit deinem Konto ab.");
        style.add(body, intro, 0);
        Button permissionButton = null;
        if (!allowed || !bondedDevices) {
            TextView hint = new TextView(activity);
            hint.setText(allowed
                ? "Schalte Bluetooth ein und kopple dein Fahrzeug in den Android-Einstellungen."
                : "Erlaube den Zugriff auf Geräte in der Nähe, um gekoppelte Geräte auszuwählen.");
            style.add(body, hint, 12);
            if (!allowed) {
                permissionButton = style.button("Bluetooth-Zugriff erlauben", false, null);
                style.add(body, permissionButton, 8);
            }
        }
        for (Choice choice : choices) choice.show(activity, style, body);
        ScrollView scroll = new ScrollView(activity);
        scroll.addView(body);
        AlertDialog dialog = activity.secureDialog().setTitle("Eigene Fahrzeuge")
            .setView(scroll).setNegativeButton("Abbrechen", null).setPositiveButton("Speichern", null).show();
        if (permissionButton != null) {
            permissionButton.setOnClickListener(view -> {
                dialog.dismiss();
                activity.requestPermissions(new String[] { Manifest.permission.BLUETOOTH_CONNECT }, PERMISSION_REQUEST);
            });
        }
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            Map<String,String> configured = new TreeMap<>();
            for (Choice choice : choices) {
                if (!choice.selected.isChecked()) continue;
                String name = choice.name.getText().toString().trim();
                if (!VehicleStore.validName(name)) {
                    choice.name.setError("Gib eine gültige Bezeichnung ein.");
                    choice.name.requestFocus();
                    return;
                }
                configured.put(choice.tag, name);
            }
            try {
                VehicleStore.edit(store, state, configured);
                saved(activity, state.local.keySet());
                dialog.dismiss();
            } catch (Exception unavailable) {
                showError(activity, "Speichern fehlgeschlagen. Öffne die Fahrzeugliste erneut und prüfe deine Auswahl.");
            }
        });
    }

    private static String summary(Map<String,String> choices) {
        return choices.isEmpty() ? "Keine Fahrzeuge" : String.join(", ", choices.values());
    }

    private static void conflict(ProtectedActivity activity, Store store, VehicleStore state) {
        activity.secureDialog().setTitle("Konflikt bei Fahrzeugen")
            .setMessage("Fahrzeuge wurden in der App und im Web geändert. Welche Seite hat bei widersprüchlichen Änderungen Vorrang?"
                + "\n\nApp: " + summary(state.local) + "\n\nWeb: " + summary(state.remote))
            .setNeutralButton("Später", null)
            .setNegativeButton("App", (d, w) -> resolve(activity, store, state, false))
            .setPositiveButton("Web", (d, w) -> resolve(activity, store, state, true))
            .show();
    }

    private static void resolve(ProtectedActivity activity, Store store, VehicleStore state, boolean useWeb) {
        try {
            VehicleStore.resolve(store, state, useWeb);
            saved(activity, state.local.keySet());
            open(activity);
        } catch (Exception unavailable) {
            showError(activity, "Der Konflikt konnte nicht übernommen werden. Öffne die Fahrzeugliste erneut.");
        }
    }

    private static void saved(Context context, Set<String> previouslySelected) {
        changed(context, previouslySelected);
        SyncJob.schedule(context);
    }

    private static void showError(Activity activity, String message) {
        Toast.makeText(activity, message, Toast.LENGTH_LONG).show();
    }
}
