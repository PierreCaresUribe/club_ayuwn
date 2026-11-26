import 'package:flutter/material.dart';

import 'charge_correction.dart';

import 'request_id.dart';

typedef CancellationCall = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);

class CancellationFailure implements Exception {
  const CancellationFailure(this.status);
  final int status;
}

class ChargeCancellationControl extends StatefulWidget {
  const ChargeCancellationControl({
    super.key,
    required this.charge,
    required this.call,
    required this.onChanged,
    this.enabled = true,
  });
  final Map<String, dynamic> charge;
  final CancellationCall call;
  final Future<void> Function() onChanged;
  final bool enabled;
  @override
  State<ChargeCancellationControl> createState() =>
      _ChargeCancellationControlState();
}

class _ChargeCancellationControlState extends State<ChargeCancellationControl> {
  Map<String, Object?>? _draft;
  Future<void> _open() async {
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _CancellationDialog(
        charge: widget.charge,
        call: widget.call,
        draft: _draft,
        remember: (value) {
          if (mounted) _draft = value;
        },
      ),
    );
    if (mounted && result != null) await widget.onChanged();
  }

  @override
  Widget build(BuildContext context) {
    final receipt = widget.charge['cancellation'];
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ChargeCorrectionControl(
            key: ValueKey('correction-${widget.charge['id']}'),
            charge: widget.charge,
            enabled: widget.enabled,
            onChanged: widget.onChanged,
            call: (method, path, [body]) async {
              try {
                return await widget.call(method, path, body);
              } on CancellationFailure catch (error) {
                throw CorrectionFailure(error.status);
              }
            },
          ),
          if (receipt is Map) ...[
            Text('Anulada: ${receipt['at']} · Administración'),
            const SizedBox(height: 6),
            Text('Motivo de anulación: ${receipt['reason']}'),
          ],
          if (widget.charge['can_cancel'] == true)
            OutlinedButton.icon(
              onPressed: widget.enabled ? _open : null,
              style: OutlinedButton.styleFrom(
                foregroundColor: Theme.of(context).colorScheme.error,
              ),
              icon: const Icon(Icons.cancel_outlined),
              label: const Text('Anular cobro'),
            ),
        ],
      ),
    );
  }
}

class _CancellationDialog extends StatefulWidget {
  const _CancellationDialog({
    required this.charge,
    required this.call,
    required this.remember,
    this.draft,
  });
  final Map<String, dynamic> charge;
  final CancellationCall call;
  final Map<String, Object?>? draft;
  final ValueChanged<Map<String, Object?>?> remember;
  @override
  State<_CancellationDialog> createState() => _CancellationDialogState();
}

class _CancellationDialogState extends State<_CancellationDialog> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  Map<String, Object?>? _body;
  bool _busy = false, _blocked = false;
  String? _error;
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  String get _kind => widget.charge['kind'] ?? 'monthly';
  @override
  void initState() {
    super.initState();
    _body = widget.draft == null
        ? null
        : Map<String, Object?>.from(widget.draft!);
    _reason.text = _body?['reason'] as String? ?? '';
  }

  @override
  void dispose() {
    _reason.dispose();
    _body = null;
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || _blocked || !_form.currentState!.validate()) return;
    _body ??= {'request_id': newRequestId(), 'reason': _reason.text.trim()};
    widget.remember(Map<String, Object?>.from(_body!));
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final data = await widget.call(
        'POST',
        '/api/cobros/$_kind/${widget.charge['id']}/anular/',
        _body,
      );
      final receipt = data['cancellation'];
      if (receipt is! Map ||
          receipt['id'] is! String ||
          !RegExp(r'^[0-9a-fA-F-]{36}$').hasMatch(receipt['id']) ||
          receipt['charge_id'] != widget.charge['id'] ||
          receipt['kind'] != _kind ||
          receipt['status'] != 'cancelled' ||
          receipt['reason'] != _body!['reason'] ||
          receipt['at'] is! String ||
          receipt['actor_name'] != 'Administración')
        throw const FormatException();
      if (!_active) return;
      widget.remember(null);
      Navigator.pop(context, true);
    } catch (error) {
      if (!_active) return;
      setState(() {
        if (error is CancellationFailure &&
            [400, 401, 403, 404, 409].contains(error.status)) {
          _blocked = error.status != 400;
          _body = null;
          widget.remember(null);
          _error = error.status == 400
              ? 'Escribe un motivo válido de hasta 300 caracteres.'
              : error.status == 409
              ? 'No se anuló el cobro. Actualiza y revisa si está pagado, ya anulado o si Flow requiere comprobación.'
              : 'No tienes autorización para anular este cobro.';
        } else {
          _error = 'No pudimos confirmar la anulación. Reintenta para comprobar la misma solicitud.';
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: AlertDialog(
      title: const Text('Anular cobro'),
      content: SingleChildScrollView(
        child: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(widget.charge['student_name'] as String),
              const SizedBox(height: 12),
              const Text(
                'El cobro dejará de estar pendiente. Se conservará su historial. Esta acción no devuelve dinero ni cancela una transacción bancaria.',
              ),
              const SizedBox(height: 16),
              TextFormField(
                controller: _reason,
                enabled: !_busy && !_blocked,
                readOnly: _body != null,
                maxLength: 300,
                minLines: 2,
                maxLines: 4,
                decoration: const InputDecoration(
                  labelText: 'Motivo de anulación',
                ),
                validator: (value) => value == null || value.trim().isEmpty
                    ? 'Indica el motivo.'
                    : null,
              ),
              if (_busy) const LinearProgressIndicator(),
              if (_error != null)
                Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.pop(context, false),
          child: const Text('Volver'),
        ),
        FilledButton(
          onPressed: _busy || _blocked ? null : _submit,
          style: FilledButton.styleFrom(
            backgroundColor: Theme.of(context).colorScheme.error,
          ),
          child: Text(
            _body == null ? 'Confirmar anulación' : 'Reintentar comprobación',
          ),
        ),
      ],
    ),
  );
}
