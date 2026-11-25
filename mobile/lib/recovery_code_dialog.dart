import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'request_id.dart';

typedef RecoveryIssueCall = Future<Map<String, dynamic>> Function(
  Map<String, Object>,
);

class RecoveryIssueFailure implements Exception {
  const RecoveryIssueFailure(this.status);
  final int status;
}

class RecoveryCodeDialog extends StatefulWidget {
  const RecoveryCodeDialog({
    super.key,
    required this.name,
    required this.username,
    required this.call,
  });
  final String name, username;
  final RecoveryIssueCall call;
  @override
  State<RecoveryCodeDialog> createState() => _RecoveryCodeDialogState();
}

class _RecoveryCodeDialogState extends State<RecoveryCodeDialog> {
  String _request = newRequestId();
  bool _verified = false, _busy = false, _blocked = false;
  Map<String, dynamic>? _receipt;
  String? _error;
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  Future<void> _issue() async {
    if (_busy || _blocked) return;
    if (!_verified) {
      setState(
        () => _error = 'Primero verifica la identidad mediante un procedimiento autorizado.',
      );
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final data = await widget.call({
        'request_id': _request,
        'identity_verified': true,
      });
      final row = data['recovery'];
      if (row is! Map<String, dynamic> ||
          row['id'] != _request ||
          row['username'] != widget.username ||
          row['ttl_minutes'] != 30 ||
          row['max_attempts'] != 5 ||
          row['expires_at_display'] is! String ||
          (row['code'] != null &&
              (row['code'] is! String ||
                  !RegExp(r'^[A-HJ-NP-Z2-9]{4}(-[A-HJ-NP-Z2-9]{4}){2}$')
                      .hasMatch(row['code']))))
        throw const FormatException();
      if (_active) setState(() => _receipt = Map.from(row));
    } catch (error) {
      if (!_active) return;
      if (error is RecoveryIssueFailure && [401, 403].contains(error.status)) {
        _receipt = null;
        Navigator.pop(context, error.status);
        return;
      }
      setState(() {
        _blocked =
            error is RecoveryIssueFailure &&
            [400, 404, 409].contains(error.status);
        _error = _blocked
            ? 'No se emitió un código. Revisa el estado de la cuenta y vuelve desde la lista.'
            : 'No se confirmó la emisión. Reintenta la misma solicitud; si ya se emitió, el código no se mostrará de nuevo.';
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _receipt = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final receipt = _receipt;
    return PopScope(
      canPop: !_busy,
      child: AlertDialog(
        title: const Text('Recuperar acceso'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(widget.name, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 8),
              Text('Usuario: ${widget.username}'),
              const SizedBox(height: 16),
              if (receipt == null) ...[
                const Text(
                  'Comprueba la identidad mediante el procedimiento autorizado del club. Proporcionar el RUN por sí solo no basta. Entrega el código únicamente a la persona verificada.',
                ),
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  value: _verified,
                  onChanged: _busy || _blocked
                      ? null
                      : (value) => setState(() => _verified = value == true),
                  title: const Text(
                    'Confirmo que verifiqué la identidad por un procedimiento autorizado',
                  ),
                ),
                const Text(
                  'El código dura 30 minutos, admite cinco intentos y sustituye cualquier código de recuperación anterior. No cambia aún la contraseña ni cierra sesiones.',
                ),
              ] else ...[
                if (receipt['code'] is String) ...[
                  const Text('Código de recuperación'),
                  const SizedBox(height: 8),
                  SelectableText(
                    receipt['code'],
                    style: Theme.of(context).textTheme.headlineSmall,
                  ),
                  TextButton.icon(
                    onPressed: () async {
                      await Clipboard.setData(
                        ClipboardData(text: receipt['code']),
                      );
                    },
                    icon: const Icon(Icons.copy),
                    label: const Text('Copiar código'),
                  ),
                ] else
                  const Text(
                    'Esta solicitud ya emitió un código. No se puede recuperar su contenido. Genera otro si no lo recibiste.',
                  ),
                Text('Caduca: ${receipt['expires_at_display']}'),
                const SizedBox(height: 12),
                const Text(
                  'La persona debe abrir Recuperar acceso en el inicio de sesión y elegir su nueva contraseña. Al completarlo se cerrarán sus sesiones anteriores.',
                ),
              ],
              if (_busy) const LinearProgressIndicator(),
              if (_error != null)
                Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: _busy ? null : () => Navigator.pop(context),
            child: const Text('Cerrar'),
          ),
          if (receipt == null)
            FilledButton(
              onPressed: _busy || _blocked ? null : _issue,
              child: const Text('Generar código'),
            ),
          if (receipt != null)
            TextButton(
              onPressed: _busy
                  ? null
                  : () {
                      setState(() {
                        _receipt = null;
                        _request = newRequestId();
                        _verified = false;
                        _error = null;
                      });
                    },
              child: const Text('Generar otro código e invalidar el anterior'),
            ),
        ],
      ),
    );
  }
}
