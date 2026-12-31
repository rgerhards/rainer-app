package net.gerhards.rainer.lunch;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.app.Dialog;
import android.app.TimePickerDialog;
import android.content.DialogInterface;
import android.graphics.Rect;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Locale;
import java.util.function.Consumer;
import org.json.JSONException;
import org.json.JSONObject;

final class VoiceTaskReview {
    interface Save { void submit(VoiceTaskReview form, JSONObject values); }

    private static final String[] MODES = {"off", "due", "custom"};
    private static final String[] MODE_LABELS = {"Keine Erinnerung", "Zur Fälligkeit", "Eigener Zeitpunkt"};
    private static final int MAX_REPEAT_DAYS = 36_500;
    private static final ZoneId BERLIN = ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy", Locale.GERMANY);
    private static final DateTimeFormatter TIME = DateTimeFormatter.ofPattern("HH:mm", Locale.GERMANY);

    private final RemindersActivity activity;
    private final EditText title, repeatDays;
    private final Button dueDate, dueTime, reminderDate, reminderTime;
    private final Spinner reminderMode;
    private final LinearLayout customReminder;
    private final TextView message;
    private final AlertDialog dialog;
    private Dialog picker;
    private LocalDate due;
    private LocalTime time;
    private LocalDateTime reminder;

    VoiceTaskReview(RemindersActivity activity, AppStyle style, String transcript, JSONObject draft, Save save) {
        this.activity = activity;
        try { due = LocalDate.parse(string(draft, "due")); }
        catch (DateTimeParseException ignored) {}
        try { time = LocalTime.parse(string(draft, "due_time")); }
        catch (DateTimeParseException ignored) {}
        try { reminder = LocalDateTime.parse(string(draft, "remind_at")); }
        catch (DateTimeParseException ignored) {}

        ScrollView scroll = new ScrollView(activity);
        LinearLayout fields = style.column();
        int spacing = style.dp(20);
        fields.setPadding(spacing, style.dp(6), spacing, spacing);
        fields.setFocusableInTouchMode(true);
        scroll.addView(fields);
        if (!transcript.trim().isEmpty()) {
            style.add(fields, style.text("Eingabe", 15, AppStyle.INK, true), 4);
            style.add(fields, style.text(transcript, 15, AppStyle.MUTED, false), 2);
        }
        String warning = string(draft, "warning");
        if (!warning.isEmpty()) style.add(fields, style.text(warning, 15, AppStyle.AMBER, false), 8);

        title = new EditText(activity);
        title.setSingleLine(true);
        title.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        title.setText(string(draft, "title"));
        label(style, fields, title, "Aufgabentitel");
        style.add(fields, title, 0);

        style.add(fields, style.text("Fälligkeit", 16, AppStyle.INK, true), 12);
        dueDate = style.button("", false, view -> chooseDate("Fälligkeitsdatum", due, value -> {
            due = value;
            if (value == null) time = null;
            updateFields();
        }, "Datum entfernen"));
        dueTime = style.button("", false, view -> chooseTime("Fälligkeitszeit", time, value -> {
            time = value;
            updateFields();
        }, "Uhrzeit entfernen"));
        style.add(fields, dueDate, 4);
        style.add(fields, dueTime, 6);

        repeatDays = new EditText(activity);
        repeatDays.setSingleLine(true);
        repeatDays.setInputType(InputType.TYPE_CLASS_NUMBER);
        repeatDays.setHint("Leer für einmalig");
        int suggestedInterval = draft.optInt("repeat_days");
        if (suggestedInterval > 0) repeatDays.setText(Integer.toString(suggestedInterval));
        label(style, fields, repeatDays, "Wiederholen alle … Tage");
        style.add(fields, repeatDays, 0);

        reminderMode = new Spinner(activity);
        ArrayAdapter<String> options = new ArrayAdapter<>(activity, android.R.layout.simple_spinner_item, MODE_LABELS);
        options.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        reminderMode.setAdapter(options);
        reminderMode.setMinimumHeight(style.dp(48));
        label(style, fields, reminderMode, "Erinnerung");
        style.add(fields, reminderMode, 0);
        String mode = string(draft, "reminder_mode");
        reminderMode.setSelection("custom".equals(mode) ? 2 : "due".equals(mode) ? 1 : 0);

        customReminder = style.column();
        style.add(fields, customReminder, 0);
        reminderDate = style.button("", false, view -> chooseDate("Erinnerungsdatum",
                reminder == null ? null : reminder.toLocalDate(), value -> {
                    if (value == null) reminder = null;
                    else reminder = value.atTime(reminder == null ? LocalTime.of(9, 0) : reminder.toLocalTime());
                    updateFields();
                }, "Datum entfernen"));
        reminderTime = style.button("", false, view -> chooseTime("Erinnerungszeit",
                reminder == null ? null : reminder.toLocalTime(), value -> {
                    reminder = reminder.toLocalDate().atTime(value);
                    updateFields();
                }, null));
        style.add(customReminder, reminderDate, 4);
        style.add(customReminder, reminderTime, 6);
        reminderMode.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                updateFields();
            }
            @Override public void onNothingSelected(AdapterView<?> parent) {}
        });
        updateFields();

        message = style.text("", 15, AppStyle.AMBER, false);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        message.setVisibility(View.GONE);
        style.add(fields, message, 10);
        dialog = activity.secureDialog().setTitle("Aufgabe prüfen").setView(scroll)
                .setNegativeButton("Abbrechen", null).setPositiveButton("Aufgabe speichern", null).create();
        dialog.setOnDismissListener(dismissed -> {
            if (picker != null) picker.dismiss();
        });
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        fields.requestFocus();
        dialog.show();
        dialog.getButton(DialogInterface.BUTTON_POSITIVE).setOnClickListener(view -> submit(save));
    }

    private static String string(JSONObject object, String key) {
        return object.isNull(key) ? "" : object.optString(key);
    }

    private static void label(AppStyle style, LinearLayout fields, View view, String text) {
        view.setId(View.generateViewId());
        TextView label = style.text(text, 16, AppStyle.INK, true);
        label.setLabelFor(view.getId());
        style.add(fields, label, 12);
    }

    private void updateFields() {
        dueDate.setText(due == null ? "Fälligkeitsdatum wählen" : "Fällig am " + DATE.format(due));
        dueTime.setText(time == null ? "Fälligkeitszeit wählen" : "Fällig um " + TIME.format(time) + " Uhr");
        dueTime.setVisibility(due == null ? View.GONE : View.VISIBLE);
        customReminder.setVisibility(reminderMode.getSelectedItemPosition() == 2 ? View.VISIBLE : View.GONE);
        reminderDate.setText(reminder == null ? "Erinnerungsdatum wählen" : "Erinnerung am " + DATE.format(reminder));
        reminderTime.setText(reminder == null ? "Erinnerungszeit wählen" : "Erinnerung um " + TIME.format(reminder) + " Uhr");
        reminderTime.setVisibility(reminder == null ? View.GONE : View.VISIBLE);
    }

    private void chooseDate(String label, LocalDate current, Consumer<LocalDate> selected,
                            String clear) {
        LocalDate initial = current == null ? LocalDate.now(BERLIN) : current;
        DatePickerDialog picker = new DatePickerDialog(activity,
                (view, year, month, day) -> selected.accept(LocalDate.of(year, month + 1, day)),
                initial.getYear(), initial.getMonthValue() - 1, initial.getDayOfMonth());
        picker.setTitle(label);
        if (clear != null && current != null) picker.setButton(DialogInterface.BUTTON_NEUTRAL, clear,
                (dialog, button) -> selected.accept(null));
        showPicker(picker);
    }

    private void chooseTime(String label, LocalTime current, Consumer<LocalTime> selected,
                            String clear) {
        LocalTime initial = current == null ? LocalTime.of(9, 0) : current;
        TimePickerDialog picker = new TimePickerDialog(activity,
                (view, hour, minute) -> selected.accept(LocalTime.of(hour, minute)),
                initial.getHour(), initial.getMinute(), true);
        picker.setTitle(label);
        if (clear != null && current != null) picker.setButton(DialogInterface.BUTTON_NEUTRAL, clear,
                (dialog, button) -> selected.accept(null));
        showPicker(picker);
    }

    private void showPicker(Dialog picker) {
        this.picker = activity.protectDialog(picker);
        picker.setOnDismissListener(dismissed -> this.picker = null);
        picker.show();
    }

    private void submit(Save save) {
        String value = title.getText().toString().trim();
        int mode = reminderMode.getSelectedItemPosition();
        if (value.isEmpty()) {
            title.setError("Bitte einen Aufgabentitel eingeben.");
            title.requestFocus();
            return;
        }
        if (mode == 1 && due == null) {
            failed("Wähle ein Fälligkeitsdatum für die Erinnerung.");
            return;
        }
        if (mode == 2 && reminder == null) {
            failed("Wähle Datum und Uhrzeit der Erinnerung.");
            return;
        }
        String interval = repeatDays.getText().toString().trim();
        int days;
        try {
            days = interval.isEmpty() ? 0 : Integer.parseInt(interval);
            if (days < 0 || days > MAX_REPEAT_DAYS) throw new NumberFormatException();
        } catch (NumberFormatException invalid) {
            repeatDays.setError("Gib eine ganze Zahl zwischen 0 und 36.500 Tagen ein.");
            repeatDays.requestFocus();
            return;
        }
        try {
            JSONObject data = new JSONObject()
                    .put("title", value)
                    .put("due", due == null ? "" : due.toString())
                    .put("due_time", due == null || time == null ? "" : TIME.format(time))
                    .put("remind_at", mode != 2 ? "" : reminder.toLocalDate() + "T" + TIME.format(reminder))
                    .put("reminder_mode", MODES[mode]);
            if (days > 0) data.put("repeat_days", Integer.toString(days));
            busy(true);
            setMessage("Aufgabe wird gespeichert …");
            save.submit(this, data);
        } catch (JSONException failure) {
            failed("Die Aufgabe konnte nicht gespeichert werden.");
        }
    }

    private void busy(boolean busy) {
        dialog.setCancelable(!busy);
        dialog.setCanceledOnTouchOutside(!busy);
        dialog.getButton(DialogInterface.BUTTON_POSITIVE).setEnabled(!busy);
        dialog.getButton(DialogInterface.BUTTON_NEGATIVE).setEnabled(!busy);
        for (View field : new View[]{title, dueDate, dueTime, repeatDays, reminderMode, reminderDate, reminderTime}) {
            field.setEnabled(!busy);
        }
    }

    private void setMessage(String text) {
        message.setVisibility(View.VISIBLE);
        message.setText(text);
        message.post(() -> message.requestRectangleOnScreen(
                new Rect(0, 0, message.getWidth(), message.getHeight())));
    }

    void failed(String reason) {
        busy(false);
        setMessage(reason);
    }

    void dismiss() { dialog.dismiss(); }
}
