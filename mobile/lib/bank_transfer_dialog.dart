import 'package:flutter/material.dart';

typedef TransferCall = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);

class TransferFailure implements Exception {
  const TransferFailure(this.status);
  final int status;
}

/// Read-only receipt for payments recorded before the app-only policy.
class BankTransferDialog extends StatefulWidget {
  const BankTransferDialog({
    super.key,
    required this.charge,
    required this.call,
    required this.receiptId,
  });
  final Map<String, dynamic> charge;
  final TransferCall call;
  final String receiptId;

  @override
  State<BankTransferDialog> createState() => _BankTransferDialogState();
}

class _BankTransferDialogState extends State<BankTransferDialog> {
  Map<String, dynamic>? _receipt;
  String? _error;
  bool _busy = false, _denied = false;
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() async {
    if (!_active || _busy || _denied) return;
    setState(() {
      _busy = true;
      _error = null;
      _receipt = null;
    });
    try {
      if (!RegExp(
        r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
      ).hasMatch(widget.receiptId)) {
        throw const FormatException();
      }
      final data = await widget.call(
        'GET',
        '/api/pagos/transferencias/${widget.receiptId}/',
      );
      if (!_active) return;
      final row = data['transfer'];
      if (row is! Map<String, dynamic> ||
          row['id'] != widget.receiptId ||
          row['charge_id'] != widget.charge['id'] ||
          row['kind'] != (widget.charge['kind'] ?? 'monthly') ||
          row['amount'] != widget.charge['amount'] ||
          row['currency'] != 'CLP' ||
          row['method'] != 'bank_transfer' ||
          row['is_test'] != true ||
          row['reference'] is! String ||
          row['received_on'] is! String ||
          !RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(row['received_on']) ||
          row['verified_at_display'] is! String) {
        throw const FormatException();
      }
      setState(() => _receipt = row);
    } catch (error) {
      if (!_active) return;
      setState(() {
        _denied =
            error is TransferFailure && {401, 403, 404}.contains(error.status);
        _receipt = null;
        _error = _denied
            ? 'Ya no tienes autorización para consultar este registro.'
            : 'No pudimos consultar el registro histórico. Vuelve a intentarlo.';
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Transferencia histórica'),
    content: SizedBox(
      width: 460,
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text(
              'Registro anterior a los pagos exclusivos desde la app. Solo consulta.',
            ),
            if (_busy) const LinearProgressIndicator(),
            if (_error != null)
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (_receipt != null) ...[
              const SizedBox(height: 16),
              Text(widget.charge['student_name']),
              Text('Monto registrado: \$${_receipt!['amount']} CLP'),
              Text('Referencia: ${_receipt!['reference']}'),
              Text(
                'Recepción: ${(_receipt!['received_on'] as String).split('-').reversed.join('/')}',
              ),
              Text('Registrada: ${_receipt!['verified_at_display']}'),
              const Text('Confirmada por Administración'),
            ],
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context, true),
        child: const Text('Cerrar'),
      ),
      if (!_denied)
        TextButton(
          onPressed: _busy ? null : _load,
          child: const Text('Actualizar'),
        ),
    ],
  );
}
