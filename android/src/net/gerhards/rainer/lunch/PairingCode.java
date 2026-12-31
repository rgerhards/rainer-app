package net.gerhards.rainer.lunch;

final class PairingCode {
    static final int GROUP_SIZE = 5;
    static final int LENGTH = 2 * GROUP_SIZE;

    private PairingCode() {}

    static String normalize(CharSequence input) {
        StringBuilder code = new StringBuilder(input.length());
        for (int i = 0; i < input.length(); i++) {
            char character = input.charAt(i);
            if (character >= 'a' && character <= 'z') character -= 'a' - 'A';
            if ((character >= 'A' && character <= 'Z') || (character >= '0' && character <= '9')) {
                code.append(character);
            }
        }
        return code.toString();
    }

    static String format(CharSequence first, CharSequence second) {
        if (first.length() != GROUP_SIZE || second.length() != GROUP_SIZE) return "";
        return first.toString() + "-" + second;
    }
}
