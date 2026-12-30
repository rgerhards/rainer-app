package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.os.Build;
import android.view.*;
import android.widget.*;

/** Shared layout and controls. All text sizes scale with Android's font preference. */
final class AppStyle {
    static final int PAPER=0xfff3f6f3, CARD=0xffffffff, INK=0xff142e2d, MUTED=0xff506765;
    static final int GREEN=0xff075a4e, MINT=0xffdef2e9, LINE=0xffdae5e0, AMBER=0xff874510;
    static final int AMBER_PAPER=0xfffdeed7;
    private final Activity screen;
    AppStyle(Activity screen) { this.screen=screen; }

    int dp(int value) { return Math.round(value*screen.getResources().getDisplayMetrics().density); }
    LinearLayout column() {
        LinearLayout body=new LinearLayout(screen);
        body.setOrientation(LinearLayout.VERTICAL);
        return body;
    }
    void add(LinearLayout parent, View child, int margin) {
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
        lp.topMargin=dp(margin);
        parent.addView(child,lp);
    }
    TextView text(String value, int size, int color, boolean bold) {
        TextView t=new TextView(screen);
        t.setText(value);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setLineSpacing(0,1.05f);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }
    GradientDrawable surface(int color, int radius, int stroke) {
        GradientDrawable bg=new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(radius));
        if (stroke!=0) bg.setStroke(dp(1),stroke);
        return bg;
    }
    RippleDrawable ripple(int color,int radius,int stroke) {
        return new RippleDrawable(ColorStateList.valueOf(0x30288f7e),
            surface(color,radius,stroke),surface(CARD,radius,0));
    }
    Button button(String label, boolean primary, View.OnClickListener action) {
        Button b=new Button(screen);
        b.setAllCaps(false);
        b.setText(label);
        b.setTextColor(new ColorStateList(new int[][]{{-android.R.attr.state_enabled},{}},
                new int[]{primary?0xffbfdbd3:0xff6a807c,primary?CARD:GREEN}));
        b.setTextSize(15);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setMinWidth(dp(48));
        b.setMinimumWidth(dp(48));
        b.setMinHeight(dp(48));
        b.setMinimumHeight(dp(48));
        b.setPadding(dp(13),dp(10),dp(13),dp(10));
        b.setBackground(ripple(primary?GREEN:MINT,13,0));
        b.setStateListAnimator(null);
        b.setOnClickListener(action);
        return b;
    }
    LinearLayout page(String title) {
        return page(title, screen::finish);
    }

    LinearLayout page(String title, Runnable backAction) {
        Window window=screen.getWindow();
        window.setStatusBarColor(PAPER);
        window.setNavigationBarColor(PAPER);
        window.getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        ScrollView root=new ScrollView(screen);
        root.setBackgroundColor(PAPER);
        root.setFillViewport(true);
        if (Build.VERSION.SDK_INT>=35) root.setOnApplyWindowInsetsListener((v,i)->{
            Insets bars=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
            v.setPadding(bars.left,bars.top,bars.right,bars.bottom);
            return i;
        });
        LinearLayout page=column();
        page.setPadding(dp(18),dp(12),dp(18),dp(32));
        // Re-evaluate the width on rotation and in split-screen.
        FrameLayout center=new FrameLayout(screen) {
            @Override protected void onMeasure(int w,int h) {
                page.getLayoutParams().width=Math.min(View.MeasureSpec.getSize(w),dp(600));
                super.onMeasure(w,h);
            }
        };
        center.addView(page,new FrameLayout.LayoutParams(-1,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL));
        root.addView(center);
        screen.setContentView(root);
        if (title!=null) {
            Button back=button("‹  Zurück",false,v->backAction.run());
            page.addView(back,new LinearLayout.LayoutParams(-2,-2));
            TextView heading=text(title,30,INK,true);
            if (Build.VERSION.SDK_INT>=28) heading.setAccessibilityHeading(true);
            add(page,heading,14);
        }
        return page;
    }
    LinearLayout card(LinearLayout page,String title) {
        LinearLayout panel=column();
        panel.setBackground(surface(CARD,19,LINE));
        panel.setPadding(dp(16),dp(15),dp(16),dp(16));
        if (title!=null && !title.isEmpty()) {
            TextView heading=text(title,20,INK,true);
            if (Build.VERSION.SDK_INT>=28) heading.setAccessibilityHeading(true);
            add(panel,heading,0);
        }
        add(page,panel,14);
        return panel;
    }
}
