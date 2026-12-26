from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lunch", "0022_locationrest_wifi_poi"),
    ]

    operations = [
        migrations.AlterField(
            model_name="powerevent",
            name="kind",
            field=models.CharField(choices=[
                ("start", "Start"),
                ("stop", "Stop"),
                ("screen_on", "Screen On"),
                ("screen_off", "Screen Off"),
                ("user_present", "User Present"),
                ("light_changed", "Light Changed"),
                ("deep_changed", "Deep Changed"),
                ("saver_changed", "Saver Changed"),
                ("power_connected", "Power Connected"),
                ("power_disconnected", "Power Disconnected"),
                ("motion", "Motion"),
                ("test_on", "Test On"),
                ("test_off", "Test Off"),
                ("sample_start", "Sample Start"),
                ("sample_end", "Sample End"),
                ("vehicle_enter", "Vehicle Enter"),
                ("vehicle_exit", "Vehicle Exit"),
                ("walk_enter", "Walk Enter"),
                ("walk_exit", "Walk Exit"),
                ("run_enter", "Run Enter"),
                ("run_exit", "Run Exit"),
                ("bike_enter", "Bike Enter"),
                ("bike_exit", "Bike Exit"),
                ("still_enter", "Still Enter"),
                ("still_exit", "Still Exit"),
                ("activity_wifi", "Activity Wifi"),
                ("activity_busy", "Activity Busy"),
                ("activity_recent", "Activity Recent"),
                ("activity_deep", "Activity Deep"),
                ("activity_stale", "Activity Stale"),
                ("activity_off", "Activity Off"),
                ("activity_blocked", "Activity Blocked"),
                ("service_recovered", "Service Recovered"),
                ("activity_sample", "Activity Sample"),
                ("wifi_grace", "Wifi Grace"),
                ("wifi_rejoined", "Wifi Rejoined"),
                ("wifi_expired", "Wifi Expired"),
                ("wifi_switch", "Wifi Switch"),
                ("wifi_vehicle", "Wifi Vehicle"),
            ], max_length=18),
        ),
    ]
