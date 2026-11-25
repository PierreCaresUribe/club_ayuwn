import 'dart:async';
import 'dart:collection';

/// Keep physical SDK operations in order without retaining a completed Future
/// from a previous caller's async zone. A caller timeout never removes a task.
class SerialNotificationOperations {
  final _pending = Queue<void Function()>();
  bool _running = false;

  Future<T> run<T>(Future<T> Function() operation) {
    final result = Completer<T>();
    final zone = Zone.current;
    _pending.add(() {
      zone.run(() {
        Future<T>.sync(operation).then<void>(
          (value) {
            result.complete(value);
            _startNext();
          },
          onError: (Object error, StackTrace stack) {
            result.completeError(error, stack);
            _startNext();
          },
        );
      });
    });
    if (!_running) _startNext();
    return result.future;
  }

  void _startNext() {
    if (_pending.isEmpty) {
      _running = false;
      return;
    }
    _running = true;
    _pending.removeFirst()();
  }
}
