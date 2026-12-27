package net.gerhards.rainer.lunch;

/** Bounded queue for two independent edges. All timestamps include suspend. */
final class VehicleFix {
    static final int TARGET_METERS = 5;
    static final long MAX_AGE_MS = 120_000L;
    private static final long DUPLICATE_MS = 60_000L;
    private static final long RETRY_MS = 10_000L;
    private static final long REUSE_MS = 15_000L;

    enum Trigger {
        CAR_START("car_start",false,0), CAR_END("car_end",false,1),
        BT_START("bt_start",true,0), BT_END("bt_end",true,1);

        final String wire;
        final boolean bluetooth;
        final int edge;

        Trigger(String wire,boolean bluetooth,int edge) {
            this.wire=wire;
            this.bluetooth=bluetooth;
            this.edge=edge;
        }
    }

    static final class Request {
        final Trigger trigger;
        final long eventAt;
        final String tag;
        final boolean carAudio;
        private long readyAt;
        private boolean retried;

        Request(Trigger trigger,long eventAt,String tag,boolean carAudio) {
            this.trigger=trigger;
            this.eventAt=eventAt;
            this.tag=tag;
            this.carAudio=carAudio;
            readyAt=eventAt;
        }
    }

    private final Request[] pending = new Request[2];
    private final long[] lastAccepted = {-1,-1};

    boolean offer(Request request,long now) {
        int edge=request.trigger.edge;
        long previous=lastAccepted[edge];
        long opposite=lastAccepted[1-edge];
        boolean newAfterOpposite=previous<opposite && opposite<request.eventAt;
        if (request.eventAt<0 || request.eventAt>now || now-request.eventAt>MAX_AGE_MS ||
                (previous>=0 && request.eventAt-previous<DUPLICATE_MS && !newAfterOpposite)) return false;
        pending[edge]=request;
        lastAccepted[edge]=request.eventAt;
        return true;
    }

    Request next(long now,java.util.function.Predicate<Request> enabled) {
        Request next=null;
        for (int edge=0;edge<pending.length;edge++) {
            Request request=pending[edge];
            if (request==null) continue;
            if (now-request.eventAt>MAX_AGE_MS || !enabled.test(request)) pending[edge]=null;
            else if (next==null || request.readyAt<next.readyAt) next=request;
        }
        return next;
    }

    long delay(Request request,long now) { return Math.max(0L,request.readyAt-now); }

    void start(Request request) { pending[request.trigger.edge]=null; }

    void retry(Request request,long now) {
        if (request.retried || now+RETRY_MS-request.eventAt>MAX_AGE_MS) return;
        request.retried=true;
        request.readyAt=now+RETRY_MS;
        int edge=request.trigger.edge;
        if (pending[edge]==null && lastAccepted[1-edge]<=request.eventAt) pending[edge]=request;
    }

    void clear() {
        java.util.Arrays.fill(pending,null);
        java.util.Arrays.fill(lastAccepted,-1L);
    }

    static boolean reusable(long now,long eventAt,long fixAt,float accuracy) {
        return accuracy>0 && accuracy<=TARGET_METERS && fixAt<=now
            && now-fixAt<=REUSE_MS && Math.abs(eventAt-fixAt)<=REUSE_MS;
    }
}
