package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.os.Bundle;

abstract class ModuleActivity extends Activity {
    private Store access;
    private String pairing;
    private final BroadcastReceiver profiles = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { verify(); }
    };

    abstract String module();

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        access = new Store(this);
        pairing = access.pairing();
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        verify();
    }

    @Override protected void onStart() {
        super.onStart();
        IntentFilter filter = new IntentFilter(Store.PROFILE_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(profiles, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(profiles, filter);
        verify();
    }

    @Override protected void onStop() {
        unregisterReceiver(profiles);
        super.onStop();
    }

    private void verify() {
        if (!access.module(module()) || !pairing.equals(access.pairing())) finish();
    }
}
