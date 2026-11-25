import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'firebase_notification_probe.dart';
import 'notification_device_controller.dart';
import 'serial_notification_operations.dart';

final _preferenceOperations = SerialNotificationOperations();
const _automaticOptOutKey = 'notification_automatic_opt_out_v1';

class FirebaseDeviceGateway implements NotificationDeviceGateway {
  @override
  Future<NotificationPermission> automaticPermission() async {
    if (kIsWeb ||
        defaultTargetPlatform != TargetPlatform.android ||
        Firebase.apps.isEmpty) {
      return NotificationPermission.unavailable;
    }
    final suppressed = await _preferenceOperations.run(
      () => SharedPreferencesAsync().getBool(_automaticOptOutKey),
    );
    if (suppressed == true) return NotificationPermission.disabledInApp;
    final settings = await FirebaseMessaging.instance.getNotificationSettings();
    return switch (settings.authorizationStatus) {
      AuthorizationStatus.authorized ||
      AuthorizationStatus.provisional => NotificationPermission.granted,
      AuthorizationStatus.notDetermined => NotificationPermission.notAsked,
      _ => NotificationPermission.denied,
    };
  }

  @override
  Future<void> setAutomaticEnabled(bool enabled) => _preferenceOperations.run(
    () => SharedPreferencesAsync().setBool(_automaticOptOutKey, !enabled),
  );

  @override
  Stream<Map<String, dynamic>> get challenges =>
      FirebaseMessaging.onMessage.map((message) => message.data);

  @override
  Future<String?> register() => FirebaseNotificationProbe().register();

  @override
  Future<void> unregister() async {
    if (kIsWeb ||
        defaultTargetPlatform != TargetPlatform.android ||
        Firebase.apps.isEmpty)
      return;
    await queueFirebaseRegistration(
      () => FirebaseMessaging.instance.unregister(),
    );
  }
}
