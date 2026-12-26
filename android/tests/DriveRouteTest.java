package net.gerhards.rainer.lunch;
public final class DriveRouteTest {
    public static void main(String[] args) {
        DriveRoute r=new DriveRoute(new double[]{49,49,49.0002,49.0002},new double[]{7,7.1,7.1,7},14600);
        assert Math.abs(r.locate(49,7.05,90,Double.NaN,0)-3650)<30;
        assert Math.abs(r.locate(49,7.05,270,Double.NaN,0)-10950)<30;
        assert Double.isNaN(r.locate(49.02,7.05,90,Double.NaN,0));
        assert Double.isNaN(r.locate(49,7.05,270,3650,2));
        assert Double.isNaN(r.locate(49,7.01,90,3650,3));
    }
}
