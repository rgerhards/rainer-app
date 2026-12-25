package net.gerhards.rainer.lunch;

import android.Manifest;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Build;

/** Passive ACL events only. No discovery, polling, location requests or alarms. */
final class BluetoothDiagnostics extends BroadcastReceiver {
    static final String ENABLED="bluetooth_diagnostics";
    private final Context context;
    private final PowerDiagnostics diagnostics;
    private boolean registered;

    BluetoothDiagnostics(Context context, PowerDiagnostics diagnostics) {
        this.context=context;
        this.diagnostics=diagnostics;
    }

    static boolean allowed(Context c) {
        return Build.VERSION.SDK_INT<31 || c.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
            ==PackageManager.PERMISSION_GRANTED;
    }

    void start() {
        IntentFilter filter=new IntentFilter(BluetoothDevice.ACTION_ACL_CONNECTED);
        filter.addAction(BluetoothDevice.ACTION_ACL_DISCONNECTED);
        try {
            // Bluetooth runs under a separate UID. Both actions are protected broadcasts.
            if (Build.VERSION.SDK_INT>=33) context.registerReceiver(this,filter,Context.RECEIVER_EXPORTED);
            else context.registerReceiver(this,filter);
            registered=true;
        } catch (RuntimeException unavailable) { failed(); }
    }

    void stop() {
        if (registered) context.unregisterReceiver(this);
        registered=false;
    }

    private void failed() {
        Diary.prefs(context).edit().putBoolean("diagnostic_error",true).apply();
    }

    private static String category(BluetoothClass type) {
        if (type==null) return "unknown";
        if (type.getMajorDeviceClass()==BluetoothClass.Device.Major.WEARABLE) return "wearable";
        switch (type.getDeviceClass()) {
            case BluetoothClass.Device.AUDIO_VIDEO_CAR_AUDIO: return "car_audio";
            case BluetoothClass.Device.AUDIO_VIDEO_HEADPHONES:
            case BluetoothClass.Device.AUDIO_VIDEO_WEARABLE_HEADSET: return "headset";
            default: return "other";
        }
    }

    @Override public void onReceive(Context c, Intent intent) {
        if (!registered || !allowed(c) || !Diary.prefs(c).getBoolean(ENABLED,false)) return;
        String action=intent.getAction();
        boolean connected=BluetoothDevice.ACTION_ACL_CONNECTED.equals(action);
        if (!connected && !BluetoothDevice.ACTION_ACL_DISCONNECTED.equals(action)) return;
        try {
            BluetoothDevice device=intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
            if (device==null || device.getBondState()!=BluetoothDevice.BOND_BONDED) return;
            String address=device.getAddress();
            if (address==null || address.equals("02:00:00:00:00:00") || address.equals("00:00:00:00:00:00")) return;
            String tag=WifiObservations.tag(WifiDiagnostics.loadKey("diary-bluetooth-tag-v1"),address);
            diagnostics.recordBluetooth(connected ? "bt_connected" : "bt_disconnected",tag,
                category(device.getBluetoothClass()));
        } catch (Exception unavailable) { failed(); }
    }
}
