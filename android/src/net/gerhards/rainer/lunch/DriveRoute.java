package net.gerhards.rainer.lunch;

/** Project an observation onto a directed route, returning metres from its start. */
final class DriveRoute {
    private final double[] lat, lon, along;
    private static final double M = 111195;

    DriveRoute(double[] lat, double[] lon, double distance) {
        this.lat=lat; this.lon=lon;
        along=new double[lat.length];
        for (int i=1;i<lat.length;i++) {
            double east=(lon[i]-lon[i-1])*Math.cos(Math.toRadians(lat[i]));
            along[i]=along[i-1]+M*Math.hypot(lat[i]-lat[i-1],east);
        }
        double raw=along[along.length-1];
        if (raw<=0 || distance<=0) throw new IllegalArgumentException();
        for(int i=1;i<along.length;i++) along[i]*=distance/raw;
    }

    double locate(double y,double x,double bearing,double previous,double seconds) {
        double scale=M*Math.cos(Math.toRadians(y));
        double best=Double.POSITIVE_INFINITY, at=Double.NaN;
        for(int i=1;i<lat.length;i++) {
            double dx=(lon[i]-lon[i-1])*scale, dy=(lat[i]-lat[i-1])*M;
            double size=dx*dx+dy*dy;
            if(size<0.01) continue;
            double px=(x-lon[i-1])*scale, py=(y-lat[i-1])*M;
            double t=Math.min(1,Math.max(0,(px*dx+py*dy)/size));
            double offset=Math.hypot(px-t*dx,py-t*dy);
            if(offset>100) continue;
            double progress=along[i-1]+t*(along[i]-along[i-1]);
            if(Double.isFinite(previous) && (progress<previous-100 || progress>previous+150+seconds*80)) continue;
            double score=offset;
            if(Double.isFinite(bearing)) {
                double alignment=Math.cos(Math.atan2(dx,dy)-Math.toRadians(bearing));
                if(alignment<0) continue;
                score+=25*(1-alignment);
            }
            if(score<best) { best=score; at=progress; }
        }
        return at;
    }
}
