import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'firebase_android_options.dart';

Future<void> _firebaseRegistrationTail = Future<void>.value();

Future<T> queueFirebaseRegistration<T>(Future<T> Function() operation) {
  final result = _firebaseRegistrationTail.then((_) => operation());
  _firebaseRegistrationTail = result.then<void>(
    (_) {},
    onError: (Object _, StackTrace __) {},
  );
  return result;
}

abstract class NotificationProbe {
  Stream<void> get messages;
  Future<String?> register();
}

Future<bool> prepareFirebaseAndroid() async {
  if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return false;
  try {
    final app = Firebase.apps.isEmpty
        ? await Firebase.initializeApp(options: firebaseAndroidOptions)
              .timeout(const Duration(seconds: 10))
        : Firebase.app();
    return app.options.projectId == firebaseAndroidOptions.projectId &&
        app.options.appId == firebaseAndroidOptions.appId;
  } catch (_) {
    return false;
  }
}

class FirebaseNotificationProbe implements NotificationProbe {
  @override
  Stream<void> get messages => FirebaseMessaging.onMessage.map<void>((_) {});

  @override
  Future<String?> register() async {
    if (!await prepareFirebaseAndroid())
      throw StateError('Notification service unavailable');
    final messaging = FirebaseMessaging.instance;
    final permission = await messaging.requestPermission();
    if (permission.authorizationStatus != AuthorizationStatus.authorized &&
        permission.authorizationStatus != AuthorizationStatus.provisional)
      return null;
    final registered = Completer<String>();
    // Subscribe first: native registration may emit its result immediately.
    final subscription = messaging.onRegistered.listen(
      (identifier) {
        if (!registered.isCompleted) registered.complete(identifier);
      },
      onError: (Object error) {
        if (!registered.isCompleted) registered.completeError(error);
      },
    );
    try {
      final results = await Future.wait<Object?>([
        registered.future,
        queueFirebaseRegistration(() => messaging.register()),
      ]).timeout(const Duration(seconds: 25));
      final identifier = results.first;
      if (identifier is! String ||
          identifier.length < 10 ||
          identifier.length > 2048 ||
          RegExp(r'\s').hasMatch(identifier))
        throw const FormatException();
      return identifier;
    } finally {
      await subscription.cancel();
    }
  }
}
