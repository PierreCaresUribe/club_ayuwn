import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'firebase_notification_probe.dart';

class NotificationProbePage extends StatefulWidget {
  const NotificationProbePage({super.key, this.probe});
  final NotificationProbe? probe;
  @override
  State<NotificationProbePage> createState() => _NotificationProbePageState();
}

class _NotificationProbePageState extends State<NotificationProbePage> {
  late final NotificationProbe _probe;
  StreamSubscription<void>? _messages;
  String? _identifier, _error;
  bool _busy = false, _denied = false, _received = false;
  @override
  void initState() {
    super.initState();
    _probe = widget.probe ?? FirebaseNotificationProbe();
    try {
      _messages = _probe.messages.listen((_) {
        if (mounted) setState(() => _received = true);
      }, onError: (Object _) {});
    } catch (_) {
      /* Failure is reported when the user starts the test. */
    }
  }

  @override
  void dispose() {
    _messages?.cancel();
    _identifier = null;
    super.dispose();
  }

  Future<void> _register() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _identifier = null;
      _error = null;
      _denied = false;
      _received = false;
    });
    try {
      final identifier = await _probe.register();
      if (!mounted) return;
      setState(() {
        _identifier = identifier;
        _denied = identifier == null;
      });
    } catch (_) {
      if (mounted)
        setState(
          () => _error = 'No se pudo confirmar el registro de notificaciones. Comprueba la conexión y vuelve a intentar.',
        );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _copy() async {
    final identifier = _identifier;
    if (identifier == null) return;
    try {
      await Clipboard.setData(ClipboardData(text: identifier));
      if (mounted)
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Identificador de prueba copiado. Pégalo solo en Firebase.',
            ),
          ),
        );
    } catch (_) {
      if (mounted)
        setState(
          () => _error =
              'No se pudo copiar el identificador. Inténtalo de nuevo.',
        );
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Notificaciones · prueba')),
    body: ListView(
      padding: const EdgeInsets.all(24),
      children: [
        const Text('Comprobar notificaciones', style: TextStyle(fontSize: 22)),
        const SizedBox(height: 16),
        const Text(
          'Prepara este dispositivo para recibir un mensaje de prueba. Android puede pedir permiso para mostrar notificaciones. Puedes seguir usando la app aunque lo rechaces.',
        ),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: _busy ? null : _register,
          icon: const Icon(Icons.notifications_outlined),
          label: Text(_busy ? 'Preparando…' : 'Preparar prueba'),
        ),
        if (_busy)
          const Padding(
            padding: EdgeInsets.only(top: 16),
            child: LinearProgressIndicator(),
          ),
        if (_denied)
          const Padding(
            padding: EdgeInsets.only(top: 16),
            child: Text(
              'Las notificaciones están desactivadas. Puedes habilitarlas en los ajustes de Android y volver a probar.',
            ),
          ),
        if (_identifier != null) ...[
          const SizedBox(height: 20),
          const Text(
            'Registro de este dispositivo confirmado. Puedes enviarle un mensaje de prueba desde Firebase.',
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _busy ? null : _copy,
            icon: const Icon(Icons.copy),
            label: const Text('Copiar identificador de prueba'),
          ),
          const SizedBox(height: 12),
          const Text(
            'Usa únicamente un mensaje genérico, sin nombres de alumnas, pagos ni información privada.',
          ),
        ],
        if (_received)
          const Padding(
            padding: EdgeInsets.only(top: 20),
            child: Text('Mensaje de prueba recibido en esta pantalla.'),
          ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
      ],
    ),
  );
}
