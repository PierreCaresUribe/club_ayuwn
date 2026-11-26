import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'request_id.dart';

typedef CorrectionCall = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);

class CorrectionFailure implements Exception {
  const CorrectionFailure(this.status);
  final int status;
}

class ChargeCorrectionNote extends StatelessWidget {
  const ChargeCorrectionNote({super.key, required this.charge});
  final Map<String, dynamic> charge;
  @override
  Widget build(BuildContext context) {
    final info = charge['correction'];
    if (info is! Map) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (info['replaces_id'] is String)
            const Text('Este registro corrige un cobro anterior.'),
          if (info['replacement_id'] is String)
            const Text(
              'Sustituido por un nuevo cobro corregido. No pagues este registro.',
            ),
          if (info['reason'] is String)
            Text('Motivo de corrección: ${info['reason']}'),
        ],
      ),
    );
  }
}

class ChargeCorrectionControl extends StatefulWidget {
  const ChargeCorrectionControl({
    super.key,
    required this.charge,
    required this.call,
    required this.onChanged,
    this.enabled = true,
  });
  final Map<String, dynamic> charge;
  final CorrectionCall call;
  final Future<void> Function() onChanged;
  final bool enabled;
  @override
  State<ChargeCorrectionControl> createState() =>
      _ChargeCorrectionControlState();
}

class _ChargeCorrectionControlState extends State<ChargeCorrectionControl> {
  Map<String, Object?>? _draft;
  Future<void> _open() async {
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _CorrectionDialog(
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
  Widget build(BuildContext context) => widget.charge['can_correct'] != true
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 12),
          child: OutlinedButton.icon(
            onPressed: widget.enabled ? _open : null,
            icon: const Icon(Icons.edit_note),
            label: const Text('Corregir monto'),
          ),
        );
}

class _CorrectionDialog extends StatefulWidget {
  const _CorrectionDialog({
    required this.charge,
    required this.call,
    required this.remember,
    this.draft,
  });
  final Map<String, dynamic> charge;
  final CorrectionCall call;
  final Map<String, Object?>? draft;
  final ValueChanged<Map<String, Object?>?> remember;
  @override
  State<_CorrectionDialog> createState() => _CorrectionDialogState();
}

class _CorrectionDialogState extends State<_CorrectionDialog> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  final _reason = TextEditingController();
  Map<String, Object?>? _body;
  bool _busy = false, _blocked = false;
  String? _error;
  String get _kind => widget.charge['kind'] ?? 'monthly';
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  @override
  void initState() {
    super.initState();
    _body = widget.draft == null
        ? null
        : Map<String, Object?>.from(widget.draft!);
    _amount.text = '${_body?['amount'] ?? widget.charge['amount']}';
    _reason.text = _body?['reason'] as String? ?? '';
  }

  @override
  void dispose() {
    _amount.dispose();
    _reason.dispose();
    _body = null;
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || _blocked || !_form.currentState!.validate()) return;
    _body ??= {
      'request_id': newRequestId(),
      'expected_amount': widget.charge['amount'],
      'amount': int.parse(_amount.text),
      'reason': _reason.text.trim(),
    };
    widget.remember(Map<String, Object?>.from(_body!));
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final data = await widget.call(
        'POST',
        '/api/cobros/$_kind/${widget.charge['id']}/corregir/',
        _body,
      );
      final receipt = data['correction'];
      if (receipt is! Map ||
          receipt['original_id'] != widget.charge['id'] ||
          receipt['replacement_id'] is! String ||
          !RegExp(r'^[0-9a-fA-F-]{36}$').hasMatch(receipt['replacement_id']) ||
          receipt['replacement_id'] == receipt['original_id'] ||
          receipt['kind'] != _kind ||
          receipt['amount'] != _body!['amount'] ||
          receipt['previous_amount'] != _body!['expected_amount'] ||
          receipt['reason'] != _body!['reason'] ||
          receipt['due_date'] is! String ||
          receipt['at'] is! String ||
          receipt['actor_name'] != 'Administración')
        throw const FormatException();
      if (!_active) return;
      widget.remember(null);
      Navigator.pop(context, true);
    } catch (error) {
      if (!_active) return;
      setState(() {
        if (error is CorrectionFailure &&
            [400, 401, 403, 404, 409].contains(error.status)) {
          _blocked = error.status != 400;
          _body = null;
          widget.remember(null);
          _error = error.status == 400
              ? 'Revisa el monto distinto y el motivo.'
              : error.status == 409
              ? 'No se corrigió: revisa si ya está pagado, anulado, corregido o tiene un intento Flow pendiente.'
              : 'No tienes autorización para corregir este cobro.';
        } else {
          _error = 'No pudimos confirmar la corrección. Reintenta la misma solicitud; no crees otro cobro.';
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
      title: const Text('Corregir monto'),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Form(
            key: _form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(widget.charge['student_name']),
                const SizedBox(height: 12),
                Text('Monto original: \$${widget.charge['amount']} CLP'),
                const SizedBox(height: 12),
                const Text(
                  'Se anulará el original y se emitirá un nuevo cobro vinculado, conservando alumna, concepto y período. No se modificará la tarifa general ni se moverá dinero. El nuevo plazo será de al menos cinco días.',
                ),
                const SizedBox(height: 20),
                TextFormField(
                  controller: _amount,
                  enabled: !_busy && !_blocked,
                  readOnly: _body != null,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(
                    labelText: 'Monto corregido en CLP',
                  ),
                  validator: (value) {
                    final amount = int.tryParse(value ?? '');
                    return amount == null ||
                            amount < (_kind == 'monthly' ? 0 : 1) ||
                            amount > 2147483647
                        ? 'Ingresa un monto entero válido.'
                        : amount == widget.charge['amount']
                        ? 'Debe ser distinto del original.'
                        : null;
                  },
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
                    labelText: 'Motivo de corrección',
                  ),
                  validator: (value) => value == null || value.trim().isEmpty
                      ? 'Indica el motivo.'
                      : null,
                ),
                if (_busy) const LinearProgressIndicator(),
                if (_error != null)
                  Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
              ],
            ),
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
          child: Text(
            _body == null
                ? 'Confirmar corrección'
                : 'Reintentar la misma corrección',
          ),
        ),
      ],
    ),
  );
}
