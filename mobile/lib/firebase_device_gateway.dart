import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'firebase_notification_probe.dart';
import 'notification_device_controller.dart';

class FirebaseDeviceGateway implements NotificationDeviceGateway {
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
