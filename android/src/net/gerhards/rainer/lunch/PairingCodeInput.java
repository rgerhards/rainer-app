package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.graphics.Typeface;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputConnectionWrapper;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

final class PairingCodeInput extends LinearLayout {
    private final EditText first;
    private final EditText second;

    PairingCodeInput(Activity activity) {
        super(activity);
        AppStyle ui = new AppStyle(activity);
        setOrientation(HORIZONTAL);
        setGravity(Gravity.CENTER_VERTICAL);
        setLayoutDirection(View.LAYOUT_DIRECTION_LTR);

        first = new EditText(activity);
        second = new EditText(activity) {
            @Override public boolean onKeyDown(int keyCode, KeyEvent event) {
                return (keyCode == KeyEvent.KEYCODE_DEL && deleteAcrossSeparator())
                        || super.onKeyDown(keyCode, event);
            }

            @Override public InputConnection onCreateInputConnection(EditorInfo editor) {
                InputConnection connection = super.onCreateInputConnection(editor);
                if (connection == null) return null;
                return new InputConnectionWrapper(connection, false) {
                    @Override public boolean deleteSurroundingText(int before, int after) {
                        return (before == 1 && after == 0 && deleteAcrossSeparator())
                                || super.deleteSurroundingText(before, after);
                    }

                    @Override public boolean deleteSurroundingTextInCodePoints(int before, int after) {
                        return (before == 1 && after == 0 && deleteAcrossSeparator())
                                || super.deleteSurroundingTextInCodePoints(before, after);
                    }
                };
            }
        };
        configure(first, "Erste fünf Zeichen des Kopplungscodes", EditorInfo.IME_ACTION_NEXT, ui);
        configure(second, "Letzte fünf Zeichen des Kopplungscodes", EditorInfo.IME_ACTION_DONE, ui);
        first.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence value, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable value) {
                if (first.hasFocus() && value.length() == PairingCode.GROUP_SIZE) first.post(() -> {
                    if (first.hasFocus() && first.getSelectionStart() == PairingCode.GROUP_SIZE
                            && first.getSelectionEnd() == PairingCode.GROUP_SIZE) focusSecond();
                });
            }
        });
        first.setOnEditorActionListener((view, action, event) -> {
            if (action != EditorInfo.IME_ACTION_NEXT) return false;
            focusSecond();
            return true;
        });

        TextView separator = ui.text("-", 20, AppStyle.INK, true);
        separator.setGravity(Gravity.CENTER);
        separator.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        addView(first, new LayoutParams(0, -2, 1));
        addView(separator, new LayoutParams(ui.dp(24), -2));
        addView(second, new LayoutParams(0, -2, 1));
    }

    private void configure(EditText field, String label, int action, AppStyle ui) {
        field.setSingleLine(true);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        field.setImeOptions(action | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        field.setImportantForAutofill(IMPORTANT_FOR_AUTOFILL_NO);
        field.setTypeface(Typeface.MONOSPACE);
        field.setTextSize(16);
        field.setTextColor(AppStyle.INK);
        field.setHintTextColor(AppStyle.MUTED);
        field.setHint("XXXXX");
        field.setContentDescription(label);
        field.setGravity(Gravity.CENTER);
        field.setMinHeight(ui.dp(48));
        field.setPadding(ui.dp(4), ui.dp(8), ui.dp(4), ui.dp(8));
        field.setFilters(new InputFilter[] { (source, start, end, destination, from, to) -> {
            if (start == end) return null;
            CharSequence inserted = source.subSequence(start, end);
            String code = PairingCode.normalize(inserted);
            if (code.length() == PairingCode.LENGTH) {
                field.post(() -> pasteCode(code));
                return "";
            }
            int space = Math.max(0, PairingCode.GROUP_SIZE - destination.length() + to - from);
            if (code.length() > space) return code.substring(0, space);
            return code.contentEquals(inserted) ? null : code;
        } });
    }

    private void pasteCode(String code) {
        first.setText(code.substring(0, PairingCode.GROUP_SIZE));
        second.setText(code.substring(PairingCode.GROUP_SIZE));
        focusSecond();
    }

    private void focusSecond() {
        second.requestFocus();
        second.setSelection(second.length());
    }

    private boolean deleteAcrossSeparator() {
        if (second.getSelectionStart() != 0 || second.getSelectionEnd() != 0 || first.length() == 0) return false;
        first.requestFocus();
        first.getText().delete(first.length() - 1, first.length());
        first.setSelection(first.length());
        return true;
    }

    String value() {
        return PairingCode.format(first.getText(), second.getText());
    }

    void showIncomplete() {
        EditText incomplete = first.length() < PairingCode.GROUP_SIZE ? first : second;
        incomplete.requestFocus();
        incomplete.setSelection(incomplete.length());
        incomplete.setError("Gib alle zehn Zeichen ein.");
    }

    void onDone(Runnable submit) {
        second.setOnEditorActionListener((view, action, event) -> {
            if (action != EditorInfo.IME_ACTION_DONE) return false;
            submit.run();
            return true;
        });
    }
}
