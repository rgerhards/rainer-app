package net.gerhards.rainer.lunch;

public final class WifiHeartbeatTest {
    public static void main(String[] args) {
        WifiHeartbeat heartbeat = new WifiHeartbeat();
        long arrived = 42_000L;
        long hour = WifiHeartbeat.INTERVAL_MS;
        heartbeat.start(arrived);
        assert !heartbeat.checkDue(arrived);
        assert !heartbeat.checkDue(arrived + hour - 1);
        assert heartbeat.checkDue(arrived + hour);
        assert !heartbeat.checkDue(arrived + hour);
        assert heartbeat.checkDue(arrived + 5 * hour);
        assert !heartbeat.checkDue(arrived + 5 * hour);

        heartbeat.start(arrived + 5 * hour);
        assert !heartbeat.checkDue(arrived + 6 * hour - 1);
        assert heartbeat.checkDue(arrived + 6 * hour);

        assert !WifiHeartbeat.advances(arrived, 0);
        assert !WifiHeartbeat.advances(arrived - hour, arrived);
        assert !WifiHeartbeat.advances(arrived + hour - 1, arrived);
        assert WifiHeartbeat.advances(arrived + hour, arrived);
    }
}
