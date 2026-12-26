package net.gerhards.rainer.lunch;

import android.content.Context;
import android.graphics.*;
import android.view.View;

/** Non-interactive illustrations. The surrounding controls carry the spoken labels. */
final class DayArt extends View {
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int icon;
    DayArt(Context context) { this(context,-1); }
    DayArt(Context context,int icon) {
        super(context);
        this.icon=icon;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    private void ridge(Canvas c,int color,float... xy) {
        Path path=new Path();
        path.moveTo(0,55);
        for (int i=0;i<xy.length;i+=2) path.lineTo(xy[i],xy[i+1]);
        path.lineTo(360,55);
        path.close();
        p.setColor(color);
        c.drawPath(path,p);
    }

    @Override protected void onDraw(Canvas c) {
        super.onDraw(c);
        if (icon<0) {
            float scale=getHeight()/54f;
            p.setColor(0xffffb366);
            c.drawCircle(.78f*getWidth(),22*scale,16*scale,p);
            c.scale(getWidth()/360f,scale);
            ridge(c,0xff398b76,0,35,55,18,98,35,176,3,226,31,255,15,272,23,303,18,360,36);
            ridge(c,0xff65b392,0,10,69,34,123,18,182,41,202,29,220,36,272,16,289,26,323,11,360,22);
            ridge(c,0xffb0e1bf,0,38,43,29,92,42,110,37,156,47,218,36,266,45,341,26,360,35);
            return;
        }
        c.scale(getWidth()/26f,getHeight()/26f);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(1.9f);
        p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeJoin(Paint.Join.ROUND);
        p.setColor(AppStyle.GREEN);
        if (icon==0) {
            c.drawCircle(13,13,10,p);
            c.drawLines(new float[]{13,7,13,13,13,13,18,16},p);
        } else if (icon==1) {
            c.drawRoundRect(3,3,17,23,2,2,p);
            c.drawLines(new float[]{17,10,20,10,20,10,20,19,20,19,23,19,23,19,23,7,23,7,20,4},p);
            c.drawLines(new float[]{11,7,7,13,7,13,13,13,13,13,9,19},p);
        } else if (icon==2) {
            c.drawLines(new float[]{3,3,3,10,7,3,7,23,11,3,11,10,3,10,11,10,21,3,21,23,21,14,16,14},p);
            Path blade=new Path();
            blade.moveTo(16,14);
            blade.quadTo(16,6,21,3);
            c.drawPath(blade,p);
        } else {
            c.drawRoundRect(2,7,24,22,3,3,p);
            c.drawLines(new float[]{9,7,9,3,9,3,17,3,17,3,17,7,7,7,7,22,19,7,19,22},p);
        }
    }
}
