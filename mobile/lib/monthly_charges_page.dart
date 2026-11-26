import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'charge_status_badge.dart';
import 'charge_cancellation.dart';
import 'charge_correction.dart';
import 'bank_transfer_dialog.dart';
import 'payment_history_page.dart';
import 'flow_review_page.dart';
import 'request_id.dart';
import 'extraordinary_charges_page.dart';
import 'flow_payment_page.dart';
import 'tariffs_page.dart'
    show selectBillingMonth, billingMonthName, selectBillingTarget;

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

typedef _Call = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);
String _money(dynamic value) =>
    '\$${'$value'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';
String _date(String value) => value.split('-').reversed.join('/');
String _message(Object error) {
  if (error is _Failure) {
    if (error.status == 403 || error.status == 404)
      return 'No tienes autorización para consultar o emitir estas mensualidades.';
    if (error.status == 409)
      return 'El período ya fue emitido o cambiaron sus datos. Actualiza y revisa una nueva vista previa.';
    if (error.status == 400) return 'Revisa el mes y el día de vencimiento.';
  }
  return 'No pudimos confirmar el resultado. Consulta o reintenta el mismo envío antes de emitir otra vez.';
}

bool _validCharge(dynamic row) =>
    row is Map<String, dynamic> &&
    row['id'] is String &&
    row['student_name'] is String &&
    row['month'] is String &&
    row['amount'] is int &&
    (row['kind'] == 'extraordinary'
        ? row['concept'] is String &&
              row['period'] is String &&
              row['collection_month'] is String
        : row['base_amount'] is int &&
              row['covered_days'] is int &&
              row['days_in_month'] is int) &&
    row['due_date'] is String &&
    row['status_name'] is String &&
    row['issued_at_display'] is String;

class MonthlyChargesPage extends StatefulWidget {
  const MonthlyChargesPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
    this.paymentLauncher,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  final FlowLauncher? paymentLauncher;
  @override
  State<MonthlyChargesPage> createState() => _MonthlyChargesPageState();
}

class _MonthlyChargesPageState extends State<MonthlyChargesPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  List<Map<String, dynamic>> _rows = [];
  Map<String, dynamic>? _summary;
  bool _consolidated = false;
  Map<String, dynamic>? _pending;
  final Map<String, Map<String, dynamic>> _paymentDrafts = {};
  final Map<String, Map<String, Object?>> _transferDrafts = {};
  String? _month, _currentMonth, _error;
  bool _busy = false,
      _loaded = false,
      _canIssue = false,
      _next = false,
      _expired = false;
  int _page = 1;
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    _search.dispose();
    _pending = null;
    _paymentDrafts.clear();
    _transferDrafts.clear();
    super.dispose();
  }

  Future<Map<String, dynamic>> _request(
    String method,
    String path, [
    Map<String, Object?>? body,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 20));
    if (response.statusCode == 401 && mounted && !_expired) {
      _expired = true;
      _pending = null;
      _paymentDrafts.clear();
      _transferDrafts.clear();
      final route = ModalRoute.of(context);
      Navigator.of(context).popUntil((item) => item == route);
      Navigator.of(context).pop(true);
    }
    if ([403, 404].contains(response.statusCode) && mounted && !_expired) {
      setState(() {
        _rows = [];
        _summary = null;
        _loaded = false;
        _canIssue = false;
        _pending = null;
        _paymentDrafts.clear();
        _transferDrafts.clear();
        _error = _message(_Failure(response.statusCode));
      });
    }
    if (![200, 201].contains(response.statusCode))
      throw _Failure(response.statusCode);
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (data is! Map<String, dynamic>) throw const FormatException();
    return data;
  }

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _summary = null;
      _canIssue = false;
      _error = null;
    });
    try {
      final path = Uri(
        path: '/api/mensualidades/',
        queryParameters: {
          'page': '$page',
          'search': _search.text.trim(),
          if (_month != null) 'month': _month!,
        },
      ).toString();
      final data = await _request('GET', path);
      if (data['results'] is! List ||
          !(data['results'] as List).every(_validCharge) ||
          data['can_issue'] is! bool ||
          data['current_month'] is! String)
        throw const FormatException();
      if (data['can_issue'] == false &&
          (data['consolidated'] != true ||
              data['summary'] is! Map ||
              !['payable_amount', 'overdue_amount', 'scheduled_amount'].every(
                (key) =>
                    data['summary'][key] is int && data['summary'][key] >= 0,
              )))
        throw const FormatException();
      if (mounted && !_expired)
        setState(() {
          _rows = List<Map<String, dynamic>>.from(data['results']);
          _canIssue = data['can_issue'];
          _consolidated = data['consolidated'] == true;
          _summary = _consolidated
              ? Map<String, dynamic>.from(data['summary'])
              : null;
          _currentMonth = data['current_month'];
          _next = data['next'] != null;
          _page = page;
          _loaded = true;
        });
    } catch (error) {
      if (mounted && !_expired) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _filterMonth() async {
    final selected = await selectBillingMonth(
      context,
      _month ?? _currentMonth!,
    );
    if (!mounted || selected == null) return;
    setState(() => _month = selected);
    await _load();
  }

  Future<void> _issue() async {
    final pending = _pending;
    final target =
        pending?['target'] as Map<String, dynamic>? ??
        await selectBillingTarget(
          context,
          call: _request,
          title: 'Elegir alumna',
          path: (page, search) => Uri(
            path: '/api/mensualidades/opciones/',
            queryParameters: {'page': '$page', 'search': search},
          ).toString(),
        );
    if (!mounted || _expired || target == null) return;
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _IssueDialog(
        call: _request,
        target: target,
        month: pending?['month'] ?? _month ?? _currentMonth!,
        pending: pending,
        remember: (value) => _pending = value,
        clear: () => _pending = null,
        onSaved: (month) => _month = month,
      ),
    );
    if (!mounted || _expired) return;
    setState(() {});
    if (result == true) await _load();
  }

  Future<void> _reviewFlow() async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => FlowReviewPage(
          accessToken: widget.accessToken,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted || _expired) return;
    if (expired == true) {
      _expired = true;
      _paymentDrafts.clear();
      _transferDrafts.clear();
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  Future<void> _history() async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => PaymentHistoryPage(
          accessToken: widget.accessToken,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted || _expired) return;
    if (expired == true) {
      _expired = true;
      _paymentDrafts.clear();
      _transferDrafts.clear();
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  Future<void> _pay(Map<String, dynamic> row) async {
    if (_busy ||
        !(ModalRoute.of(context)?.isCurrent ?? false) ||
        _expired ||
        !_consolidated ||
        row['can_pay_online'] != true ||
        row['payable'] != true)
      return;
    final key = '${row['kind']}:${row['id']}';
    final result = await Navigator.of(context).push<FlowPaymentExit>(
      MaterialPageRoute(
        builder: (_) => FlowPaymentPage(
          accessToken: widget.accessToken,
          charge: row,
          clientFactory: widget.clientFactory,
          launcher: widget.paymentLauncher,
          draft: _paymentDrafts[key],
          remember: (value) {
            if (!mounted || _expired) return;
            if (value == null) {
              _paymentDrafts.remove(key);
            } else {
              _paymentDrafts[key] = value;
            }
          },
        ),
      ),
    );
    if (!mounted || _expired) return;
    if (result == FlowPaymentExit.expired) {
      _expired = true;
      _paymentDrafts.clear();
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  Future<void> _transfer(Map<String, dynamic> row) async {
    if (_busy || _expired || !_canIssue) return;
    final key = '${row['kind'] ?? 'monthly'}:${row['id']}';
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => BankTransferDialog(
        charge: row,
        draft: _transferDrafts[key],
        receiptId: row['transfer_id'] as String?,
        remember: (value) {
          if (!mounted || _expired) return;
          if (value == null) {
            _transferDrafts.remove(key);
          } else {
            _transferDrafts[key] = value;
          }
        },
        call: (method, path, [body]) async {
          try {
            return await _request(method, path, body);
          } on _Failure catch (error) {
            throw TransferFailure(error.status);
          }
        },
      ),
    );
    if (mounted && !_expired && result != null) await _load(_page);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(_consolidated ? 'Mis cobros' : 'Mensualidades')),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Consulta los montos y vencimientos registrados. Los cobros vencidos no bloquean entrenamientos.',
        ),
        if (_loaded && _summary != null) ...[
          const SizedBox(height: 16),
          Card.filled(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Total pendiente actual'),
                  Text(
                    _money(_summary!['payable_amount']),
                    style: Theme.of(context).textTheme.headlineSmall,
                  ),
                  if (_summary!['overdue_amount'] > 0)
                    Text(
                      'De ese total, vencido: ${_money(_summary!['overdue_amount'])}',
                    ),
                  Text(
                    'Programados para meses siguientes: ${_money(_summary!['scheduled_amount'])}',
                  ),
                  const SizedBox(height: 8),
                  const Text('Incluye todos los conceptos de esta consulta.'),
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 16),
        OutlinedButton.icon(
          onPressed: _busy || _currentMonth == null ? null : _filterMonth,
          icon: const Icon(Icons.calendar_month),
          label: Text(
            _month == null
                ? 'Filtrar por mes de cobro'
                : 'Mes de cobro: ${billingMonthName(_month!)}',
          ),
        ),
        if (_month != null)
          TextButton(
            onPressed: _busy
                ? null
                : () {
                    setState(() => _month = null);
                    _load();
                  },
            child: const Text('Mostrar todos los meses'),
          ),
        TextField(
          controller: _search,
          enabled: !_busy,
          decoration: InputDecoration(
            labelText: 'Buscar alumna',
            suffixIcon: IconButton(
              onPressed: _busy ? null : () => _load(),
              icon: const Icon(Icons.search),
            ),
          ),
          onSubmitted: (_) => _load(),
        ),
        const SizedBox(height: 16),
        if (_loaded) ...[
          OutlinedButton.icon(
            onPressed: _busy ? null : _history,
            icon: const Icon(Icons.history),
            label: const Text('Historial de pagos'),
          ),
          const SizedBox(height: 12),
        ],
        if (_loaded && _canIssue) ...[
          OutlinedButton.icon(
            onPressed: _busy ? null : _reviewFlow,
            icon: const Icon(Icons.manage_search),
            label: const Text('Revisar intentos de Flow'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _busy || _pending != null
                ? null
                : () async {
                    final expired = await Navigator.of(context).push<bool>(
                      MaterialPageRoute(
                        builder: (_) => ExtraordinaryChargesPage(
                          accessToken: widget.accessToken,
                          clientFactory: widget.clientFactory,
                        ),
                      ),
                    );
                    if (mounted && expired == true)
                      Navigator.pop(context, true);
                  },
            icon: const Icon(Icons.note_add_outlined),
            label: const Text('Cobros extraordinarios'),
          ),
          const SizedBox(height: 12),
        ],
        if (_canIssue && _loaded)
          FilledButton.icon(
            onPressed: _busy ? null : _issue,
            icon: const Icon(Icons.receipt_long),
            label: Text(
              _pending == null
                  ? 'Generar mensualidad'
                  : 'Reintentar emisión pendiente',
            ),
          ),
        if (_pending != null)
          const Padding(
            padding: EdgeInsets.only(top: 12),
            child: Text(
              'Hay una emisión sin confirmar. Reintenta el mismo envío antes de generar otro.',
            ),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: _busy ? null : () => _load(),
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar'),
          ),
        ),
        if (_busy) const LinearProgressIndicator(),
        if (_error != null)
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (_loaded && _rows.isEmpty)
          const Text(
            'No hay cobros para esta búsqueda entre las alumnas que puedes consultar.',
          ),
        for (final row in _rows)
          _ChargeCard(
            row: row,
            cancellationAction: _canIssue
                ? ChargeCancellationControl(
                    key: ValueKey('charge-actions-${row['id']}'),
                    charge: row,
                    enabled: !_busy,
                    onChanged: () => _load(_page),
                    call: (method, path, [body]) async {
                      try {
                        return await _request(method, path, body);
                      } on _Failure catch (error) {
                        throw CancellationFailure(error.status);
                      }
                    },
                  )
                : null,
            guardianView: _consolidated,
            onTransfer:
                _canIssue &&
                    !_busy &&
                    (row['transfer_id'] is String ||
                        (row['payable'] == true && row['amount'] > 0))
                ? () => _transfer(row)
                : null,
            onPay:
                _consolidated &&
                    row['can_pay_online'] == true &&
                    row['payable'] == true &&
                    !_busy
                ? () => _pay(row)
                : null,
          ),
        if (_loaded)
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: _busy || _page == 1 ? null : () => _load(_page - 1),
                child: const Text('Anterior'),
              ),
              Text('Página $_page'),
              TextButton(
                onPressed: _busy || !_next ? null : () => _load(_page + 1),
                child: const Text('Siguiente'),
              ),
            ],
          ),
      ],
    ),
  );
}

class _ChargeCard extends StatelessWidget {
  const _ChargeCard({
    required this.row,
    this.onPay,
    this.onTransfer,
    this.cancellationAction,
    this.guardianView = false,
  });
  final Map<String, dynamic> row;
  final VoidCallback? onPay;
  final VoidCallback? onTransfer;
  final Widget? cancellationAction;
  final bool guardianView;
  @override
  Widget build(BuildContext context) => Card.outlined(
    margin: const EdgeInsets.only(top: 12, bottom: 4),
    child: Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            row['student_name'],
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 8),
          Text(billingMonthName(row['month'])),
          if (row['kind'] == 'extraordinary') ...[
            const SizedBox(height: 8),
            Text(row['concept']),
            Text('Período del concepto: ${billingMonthName(row['period'])}'),
          ],
          const SizedBox(height: 12),
          Text(
            _money(row['amount']),
            style: Theme.of(context).textTheme.titleLarge,
          ),
          const SizedBox(height: 8),
          ChargeStatusBadge(status: row['status'], label: row['status_name']),
          const SizedBox(height: 12),
          if (row['calculation_kind'] == 'corrected')
            const Text('Monto corregido por Administración')
          else if (row['kind'] != 'extraordinary' &&
              (row['calculation_kind'] == 'legacy_prorated' ||
                  row['covered_days'] != row['days_in_month']))
            Text(
              'Cálculo anterior conservado: ${_money(row['base_amount'])} × ${row['covered_days']}/${row['days_in_month']} días',
            )
          else if (row['kind'] != 'extraordinary')
            Text('Tarifa mensual completa: ${_money(row['base_amount'])}'),
          if (row['amount'] > 0) Text('Vence: ${_date(row['due_date'])}'),
          if (row['late_issue'] == true && row['amount'] > 0)
            const Text('Incluye cinco días desde la emisión tardía.'),
          const SizedBox(height: 10),
          Text('Emitida: ${row['issued_at_display']} · Administración'),
          ChargeCorrectionNote(charge: row),
          if (cancellationAction != null) cancellationAction!,
          if (row['status'] == 'cancelled')
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text('Este cobro no requiere pago.'),
            ),
          if (onTransfer != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: OutlinedButton.icon(
                onPressed: onTransfer,
                icon: Icon(
                  row['transfer_id'] is String
                      ? Icons.receipt_long
                      : Icons.account_balance,
                ),
                label: Text(
                  row['transfer_id'] is String
                      ? 'Ver transferencia'
                      : 'Registrar transferencia',
                ),
              ),
            ),
          if (onPay != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: FilledButton.icon(
                onPressed: onPay,
                icon: const Icon(Icons.open_in_browser),
                label: Text(
                  row['flow_environment'] == 'production'
                      ? 'Pagar en Flow · dinero real'
                      : 'Pagar en Flow · prueba',
                ),
              ),
            ),
          if (onPay == null &&
              row['amount'] > 0 &&
              row['status'] != 'paid' &&
              row['status'] != 'cancelled')
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(
                guardianView ? 'El pago en Flow aún no está habilitado.' : 'El pago en Flow se inicia desde la cuenta del apoderado autorizado.',
              ),
            ),
        ],
      ),
    ),
  );
}

class _IssueDialog extends StatefulWidget {
  const _IssueDialog({
    required this.call,
    required this.target,
    required this.month,
    required this.remember,
    required this.clear,
    required this.onSaved,
    this.pending,
  });
  final _Call call;
  final Map<String, dynamic> target;
  final String month;
  final Map<String, dynamic>? pending;
  final ValueChanged<Map<String, dynamic>> remember;
  final VoidCallback clear;
  final ValueChanged<String> onSaved;
  @override
  State<_IssueDialog> createState() => _IssueDialogState();
}

class _IssueDialogState extends State<_IssueDialog> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _due;
  late String _month;
  Map<String, dynamic>? _data;
  Map<String, Object?>? _body;
  String? _error;
  bool _busy = false, _blocked = false;
  @override
  void initState() {
    super.initState();
    _month = widget.month;
    _due = TextEditingController(text: '${widget.pending?['due_day'] ?? 5}');
    if (widget.pending != null) {
      _data = Map<String, dynamic>.from(widget.pending!['preview']);
      _body = Map<String, Object?>.from(widget.pending!['body']);
    } else {
      _preview();
    }
  }

  @override
  void dispose() {
    _due.dispose();
    super.dispose();
  }

  Future<void> _chooseMonth() async {
    final value = await selectBillingMonth(context, _month);
    if (!mounted || value == null) return;
    setState(() {
      _month = value;
      _data = null;
    });
    await _preview();
  }

  Future<void> _preview() async {
    final day = int.tryParse(_due.text);
    if (_busy || _body != null) return;
    if (day == null || day < 1 || day > 31) {
      setState(() => _error = 'Ingresa un día entre 1 y 31.');
      return;
    }
    setState(() {
      _busy = true;
      _data = null;
      _error = null;
    });
    try {
      final data = await widget.call(
        'GET',
        '/api/alumnas/${widget.target['id']}/mensualidades/vista-previa/?month=$_month&due_day=$day',
      );
      if (data['can_issue'] is! bool || data['message'] is! String)
        throw const FormatException();
      if (data['can_issue'] == true) {
        final c = data['calculation'];
        if (data['preview_token'] is! String ||
            c is! Map ||
            c['amount'] is! int ||
            c['base_amount'] is! int ||
            c['due_date'] is! String ||
            c['covered_days'] is! int ||
            c['days_in_month'] is! int)
          throw const FormatException();
      }
      if (data['existing'] != null && !_validCharge(data['existing']))
        throw const FormatException();
      if (mounted) setState(() => _data = data);
    } catch (error) {
      if (mounted) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (_busy ||
        _blocked ||
        _data?['can_issue'] != true ||
        !_form.currentState!.validate())
      return;
    if (_body == null) {
      final amount = _data!['calculation']['amount'];
      final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Confirmar emisión'),
          content: Text(
            '${widget.target['name']}\n${billingMonthName(_month)}\n${_money(amount)}\n\n${amount == 0 ? 'Se registrará sin cobro.' : 'Se registrará una deuda pendiente; todavía no se realizará ningún pago.'}',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancelar'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Confirmar emisión'),
            ),
          ],
        ),
      );
      if (!mounted || accepted != true) return;
      _body = {
        'request_id': newRequestId(),
        'preview_token': _data!['preview_token'],
      };
      widget.remember({
        'target': widget.target,
        'month': _month,
        'due_day': int.parse(_due.text),
        'preview': _data!,
        'body': Map<String, Object?>.unmodifiable(_body!),
      });
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final data = await widget.call(
        'POST',
        '/api/alumnas/${widget.target['id']}/mensualidades/emitir/',
        _body,
      );
      if (!_validCharge(data['charge'])) throw const FormatException();
      widget.clear();
      widget.onSaved(_month);
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted)
        setState(() {
          _error = _message(error);
          if (error is _Failure &&
              [400, 403, 404, 409].contains(error.status)) {
            _blocked = true;
            _data = null;
            widget.clear();
          }
        });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final calc = _data?['calculation'] as Map?;
    return PopScope(
      canPop: !_busy,
      child: AlertDialog(
        title: const Text('Generar mensualidad'),
        content: SizedBox(
          width: 460,
          child: SingleChildScrollView(
            child: Form(
              key: _form,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(widget.target['name']),
                  const SizedBox(height: 16),
                  const Text('Mes de la mensualidad'),
                  OutlinedButton.icon(
                    onPressed: _busy || _body != null || _blocked
                        ? null
                        : _chooseMonth,
                    icon: const Icon(Icons.calendar_month),
                    label: Text(billingMonthName(_month)),
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _due,
                    enabled: !_busy && _body == null && !_blocked,
                    keyboardType: TextInputType.number,
                    inputFormatters: [
                      FilteringTextInputFormatter.digitsOnly,
                      LengthLimitingTextInputFormatter(2),
                    ],
                    decoration: const InputDecoration(
                      labelText: 'Día normal de vencimiento',
                      helperText: 'Del 1 al 31, para esta emisión.',
                    ),
                    onChanged: (_) => setState(() => _data = null),
                    validator: (value) {
                      final day = int.tryParse(value ?? '');
                      return day == null || day < 1 || day > 31
                          ? 'Ingresa un día entre 1 y 31.'
                          : null;
                    },
                  ),
                  const SizedBox(height: 8),
                  TextButton(
                    onPressed: _busy || _body != null || _blocked
                        ? null
                        : _preview,
                    child: const Text('Revisar cálculo'),
                  ),
                  if (_busy) const LinearProgressIndicator(),
                  if (_data != null) ...[
                    const SizedBox(height: 12),
                    Text(_data!['message']),
                    if (_data!['existing'] != null)
                      _ChargeCard(
                        row: Map<String, dynamic>.from(_data!['existing']),
                      ),
                  ],
                  if (calc != null) ...[
                    const SizedBox(height: 16),
                    Text(
                      _money(calc['amount']),
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'Tarifa mensual completa: ${_money(calc['base_amount'])}',
                    ),
                    Text(
                      calc['source'] == 'student'
                          ? 'Tarifa individual del mes'
                          : 'Tarifa del grupo al inicio del período',
                    ),
                    if (calc['amount'] > 0)
                      Text('Vencimiento: ${_date(calc['due_date'])}'),
                    if (calc['late_issue'] == true && calc['amount'] > 0)
                      const Text(
                        'Emisión tardía: cinco días calendario para pagar.',
                      ),
                    if (calc['amount'] == 0)
                      Text(
                        calc['base_amount'] == 0
                            ? 'Beca completa: sin cobro.'
                            : 'Sin cobro por redondeo.',
                      ),
                  ],
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Text(
                        _error!,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: _busy ? null : () => Navigator.pop(context, _blocked),
            child: Text(_blocked ? 'Cerrar y actualizar' : 'Cerrar'),
          ),
          FilledButton(
            onPressed: _busy || _blocked || _data?['can_issue'] != true
                ? null
                : _save,
            child: Text(
              _busy
                  ? 'Guardando…'
                  : _body != null
                  ? 'Reintentar el mismo envío'
                  : calc?['amount'] == 0
                  ? 'Registrar sin cobro'
                  : 'Emitir mensualidad',
            ),
          ),
        ],
      ),
    );
  }
}
