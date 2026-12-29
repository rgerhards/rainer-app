package net.gerhards.rainer.lunch;

import android.Manifest;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.SystemClock;
import javax.crypto.SecretKey;

/** Passive ACL events only. Reports opted-in vehicle edges to the active diary. */
final class BluetoothDiagnostics extends BroadcastReceiver {
    static final String ENABLED="bluetooth_diagnostics";
    private static final String TAG_ALIAS="diary-bluetooth-tag-v1";
    private static SecretKey cachedKey;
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
        filter.addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED);
        filter.addAction(BluetoothAdapter.ACTION_STATE_CHANGED);
        try {
            // Bluetooth runs under a separate UID. Both actions are protected broadcasts.
            if (Build.VERSION.SDK_INT>=33) context.registerReceiver(this,filter,Context.RECEIVER_EXPORTED);
            else context.registerReceiver(this,filter);
            registered=true;
        } catch (RuntimeException unavailable) { failed(); }
    }

    void stop() {
        if (registered) {
            context.unregisterReceiver(this);
            AdaptiveTrack.clearConnections();
        }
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

    static synchronized String tag(BluetoothDevice device) throws Exception {
        String address=device.getAddress();
        if (address==null || address.equals("02:00:00:00:00:00") || address.equals("00:00:00:00:00:00"))
            return null;
        if (cachedKey==null) cachedKey=WifiDiagnostics.loadKey(TAG_ALIAS);
        return WifiObservations.tag(cachedKey,address);
    }

    @Override public void onReceive(Context c, Intent intent) {
        if (!registered) return;
        if (!allowed(c)) {
            AdaptiveTrack.clearConnections();
            Tracking.departureBluetoothLost(null);
            return;
        }
        boolean log=Diary.prefs(c).getBoolean(ENABLED,false);
        String action=intent.getAction();
        if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
            if (intent.getIntExtra(BluetoothAdapter.EXTRA_STATE,-1)!=BluetoothAdapter.STATE_ON) {
                AdaptiveTrack.clearConnections();
                Tracking.departureBluetoothLost(null);
            }
            return;
        }
        boolean bondChanged=BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action);
        boolean connected=BluetoothDevice.ACTION_ACL_CONNECTED.equals(action);
        if (!bondChanged && !connected && !BluetoothDevice.ACTION_ACL_DISCONNECTED.equals(action)) return;
        try {
            BluetoothDevice device=intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
            if (device==null) { if (!connected) AdaptiveTrack.clearConnections(); return; }
            if (bondChanged || device.getBondState()!=BluetoothDevice.BOND_BONDED) {
                if (device.getBondState()!=BluetoothDevice.BOND_BONDED) {
                    String tag=tag(device);
                    AdaptiveTrack.connection(tag,false);
                    if (tag!=null) Tracking.departureBluetoothLost(tag);
                }
                return;
            }
            String tag=tag(device);
            if (tag==null) return;
            if (!connected || Vehicles.owns(c,tag)) AdaptiveTrack.connection(tag,connected);
            String type=log ? category(device.getBluetoothClass()) : null;
            if (log) diagnostics.recordBluetooth(connected ? "bt_connected" : "bt_disconnected",tag,type);
            Tracking.vehicleBluetooth(connected,SystemClock.elapsedRealtime(),tag,"car_audio".equals(type));
        } catch (Exception unavailable) { AdaptiveTrack.clearConnections(); failed(); }
    }
}
