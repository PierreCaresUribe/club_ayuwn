import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'firebase_android_options.dart';
import 'notice_inbox_controller.dart';

NoticeOpening? parseNoticeOpening(
  Map<String, dynamic> data, {
  bool legacyNotification = false,
}) {
  if (data.isEmpty && legacyNotification) return const NoticeOpening();
  final id = data['delivery_id'];
  if (data['type'] != 'club_notice' ||
      id is! String ||
      !RegExp(noticeDeliveryPattern).hasMatch(id)) {
    return null;
  }
  return NoticeOpening(id);
}

class FirebaseNoticeEvents implements NoticeEvents {
  bool get _ready =>
      !kIsWeb &&
      defaultTargetPlatform == TargetPlatform.android &&
      Firebase.apps.isNotEmpty &&
      Firebase.app().options.projectId == firebaseAndroidOptions.projectId;
  NoticeOpening? _parse(RemoteMessage value) => parseNoticeOpening(
    value.data,
    legacyNotification: value.notification != null,
  );

  @override
  Stream<void> get foreground => !_ready
      ? const Stream.empty()
      : FirebaseMessaging.onMessage
            .where((message) => _parse(message) != null)
            .map<void>((_) {});
  @override
  Stream<NoticeOpening> get openings => !_ready
      ? const Stream.empty()
      : FirebaseMessaging.onMessageOpenedApp
            .map(_parse)
            .where((value) => value != null)
            .cast<NoticeOpening>();
  @override
  Future<NoticeOpening?> initialOpening() async {
    if (!_ready) return null;
    final message = await FirebaseMessaging.instance
        .getInitialMessage()
        .timeout(const Duration(seconds: 10));
    return message == null ? null : _parse(message);
  }
}
