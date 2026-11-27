import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

const noticeDeliveryPattern = r'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$';

class NoticeOpening {
  const NoticeOpening([this.deliveryId]);
  final String? deliveryId;
}

abstract class NoticeEvents {
  Stream<void> get foreground;
  Stream<NoticeOpening> get openings;
  Future<NoticeOpening?> initialOpening();
}

class NoticeInboxController extends ChangeNotifier {
  NoticeInboxController({
    this.clientFactory,
    this.onExpired,
    this.pollInterval = const Duration(minutes: 1),
  });
  final http.Client Function()? clientFactory;
  final VoidCallback? onExpired;
  final Duration pollInterval;
  String? _token;
  int _generation = 0;
  int? _unread;
  int? _refreshing;
  bool _again = false, _active = true, _disposed = false;
  Timer? _timer;
  NoticeOpening? _opening;
  int _openingSequence = 0, _snapshotVersion = 0;
  int? get unreadCount => _unread;
  NoticeOpening? get opening => _opening;
  int get openingSequence => _openingSequence;
  int get snapshotVersion => _snapshotVersion;

  void requestOpening(NoticeOpening value) {
    if (_disposed ||
        (value.deliveryId != null &&
            !RegExp(noticeDeliveryPattern).hasMatch(value.deliveryId!))) {
      return;
    }
    _opening = value;
    _openingSequence++;
    notifyListeners();
  }

  void consumeOpening(String? deliveryId) {
    if (_opening?.deliveryId == deliveryId) _opening = null;
  }

  void attachSession(String token) {
    detach(keepOpening: true);
    _token = token;
    _restartTimer();
    unawaited(refresh());
  }

  void detach({bool keepOpening = false}) {
    _generation++;
    _token = null;
    _unread = null;
    _refreshing = null;
    _again = false;
    _timer?.cancel();
    _timer = null;
    if (!keepOpening) _opening = null;
  }

  void setActive(bool value) {
    _active = value;
    _restartTimer();
    if (value) unawaited(refresh());
  }

  void _restartTimer() {
    _timer?.cancel();
    _timer = null;
    if (_active && _token != null && pollInterval > Duration.zero) {
      _timer = Timer.periodic(pollInterval, (_) => unawaited(refresh()));
    }
  }

  Future<void> refresh() async {
    final token = _token;
    if (_disposed || token == null || !_active) return;
    final generation = _generation;
    if (_refreshing == generation) {
      _again = true;
      return;
    }
    _refreshing = generation;
    final client = clientFactory?.call() ?? http.Client();
    bool current() =>
        !_disposed && generation == _generation && _token == token;
    try {
      final request = http.Request('GET', apiUri('/api/avisos/no-leidos/'))
        ..followRedirects = false
        ..headers['Authorization'] = 'Bearer $token';
      final response = await client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 10));
      if (!current()) return;
      if (response.statusCode == 401) {
        detach(keepOpening: true);
        onExpired?.call();
        return;
      }
      if (response.statusCode != 200) throw const FormatException();
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is! Map ||
          data['unread_count'] is! int ||
          data['unread_count'] < 0) {
        throw const FormatException();
      }
      _unread = data['unread_count'] as int;
      _snapshotVersion++;
      notifyListeners();
    } catch (_) {
      if (current()) {
        // Unknown/offline is not a fabricated zero or another account's count.
        _unread = null;
        notifyListeners();
      }
    } finally {
      client.close();
      if (current()) {
        _refreshing = null;
        if (_again) {
          _again = false;
          unawaited(refresh());
        }
      }
    }
  }

  @override
  void dispose() {
    _disposed = true;
    detach();
    super.dispose();
  }
}
