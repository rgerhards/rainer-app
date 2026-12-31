package net.gerhards.rainer.lunch;

public final class PairingCodeTest {
    public static void main(String[] args) {
        assert "ABCDE12345".equals(PairingCode.normalize(" abcde-12345\n"));
        assert "ABCDE12345".equals(PairingCode.normalize("ABCDE12345"));
        assert "ABCDE12345".equals(PairingCode.normalize("abcde\u221212345"));
        assert "ABCDE-12345".equals(PairingCode.format("ABCDE", "12345"));
        assert "".equals(PairingCode.format("ABCD", "12345"));
        assert "".equals(PairingCode.format("ABCDE", "123456"));
    }
}
