import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'charge_status_badge.dart';
import 'payment_refunds_page.dart';
import 'tariffs_page.dart' show billingMonthName, selectBillingMonth;

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

Future<Map<String, dynamic>> _get(
  http.Client client,
  String token,
  String path,
) async {
  final request = http.Request('GET', apiUri(path))
    ..followRedirects = false
    ..headers['Authorization'] = 'Bearer $token';
  final response = await client
      .send(request)
      .then(http.Response.fromStream)
      .timeout(const Duration(seconds: 20));
  if (response.statusCode != 200) throw _Failure(response.statusCode);
  final data = jsonDecode(utf8.decode(response.bodyBytes));
  if (data is! Map<String, dynamic>) throw const FormatException();
  return data;
}

bool _valid(dynamic row) =>
    row is Map<String, dynamic> &&
    row['id'] is String &&
    RegExp(
      r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
    ).hasMatch(row['id']) &&
    {'flow', 'transfer'}.contains(row['source']) &&
    {'monthly', 'extraordinary'}.contains(row['kind']) &&
    row['charge_id'] is String &&
    row['student_name'] is String &&
    row['concept'] is String &&
    row['amount'] is int &&
    row['amount'] > 0 &&
    row['currency'] == 'CLP' &&
    ((row['is_test'] == true &&
            ((row['source'] == 'flow' &&
                    (row['environment'] == null ||
                        row['environment'] == 'sandbox')) ||
                (row['source'] == 'transfer' &&
                    (row['environment'] == null ||
                        row['environment'] == 'manual')))) ||
        (row['is_test'] == false &&
            row['source'] == 'flow' &&
            row['environment'] == 'production')) &&
    row['status'] == 'paid' &&
    row['status_name'] is String &&
    row['method_name'] is String &&
    row['registered_at_display'] is String &&
    row['registered_by_name'] is String &&
    row['period'] is String &&
    row['collection_month'] is String &&
    (row['received_on'] == null || row['received_on'] is String) &&
    (row['refund_summary'] == null ||
        validRefundSummary(row['refund_summary'], row['amount']));

String _money(dynamic amount) =>
    '\$${'$amount'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';
String _message(Object error) =>
    error is _Failure && {403, 404}.contains(error.status)
    ? 'No tienes autorización para consultar este pago o historial.'
    : 'No pudimos consultar los pagos. Vuelve a intentarlo.';

class PaymentHistoryPage extends StatefulWidget {
  const PaymentHistoryPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  @override
  State<PaymentHistoryPage> createState() => _PaymentHistoryPageState();
}

class _PaymentHistoryPageState extends State<PaymentHistoryPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  List<Map<String, dynamic>> _rows = [];
  String? _month, _currentMonth, _error;
  bool _busy = false, _loaded = false, _expired = false, _next = false;
  int _page = 1;
  bool get _active =>
      mounted && !_expired && (ModalRoute.of(context)?.isCurrent ?? false);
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
    _rows = [];
    super.dispose();
  }

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _error = null;
    });
    try {
      final path = Uri(
        path: '/api/pagos/historial/',
        queryParameters: {
          'page': '$page',
          'search': _search.text.trim(),
          'month': ?_month,
        },
      ).toString();
      final data = await _get(_client, widget.accessToken, path);
      if (!mounted || !_active) return;
      if (data['results'] is! List ||
          !(data['results'] as List).every(_valid) ||
          data['count'] is! int ||
          data['count'] < 0 ||
          data['current_month'] is! String ||
          !RegExp(r'^\d{4}-\d{2}$').hasMatch(data['current_month'])) {
        throw const FormatException();
      }
      setState(() {
        _rows = List<Map<String, dynamic>>.from(data['results']);
        _loaded = true;
        _currentMonth = data['current_month'];
        _next = data['next'] != null;
        _page = page;
      });
    } catch (error) {
      if (!mounted || !_active) return;
      if (error is _Failure && error.status == 401) {
        _expired = true;
        _rows = [];
        Navigator.pop(context, true);
        return;
      }
      setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _open(Map<String, dynamic> row) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => _PaymentDetailPage(
          accessToken: widget.accessToken,
          selected: row,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted || _expired) return;
    if (expired == true) {
      _expired = true;
      _rows = [];
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Historial de pagos')),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Consulta los pagos registrados y abre cada uno para revisar su detalle.',
        ),
        const SizedBox(height: 16),
        OutlinedButton.icon(
          icon: const Icon(Icons.calendar_month),
          label: Text(
            _month == null
                ? 'Filtrar por mes de registro'
                : 'Registro: ${billingMonthName(_month!)}',
          ),
          onPressed: _busy || _currentMonth == null
              ? null
              : () async {
                  final month = await selectBillingMonth(
                    context,
                    _month ?? _currentMonth!,
                  );
                  if (!mounted || month == null) return;
                  setState(() => _month = month);
                  await _load();
                },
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
          onSubmitted: (_) => _load(),
          decoration: InputDecoration(
            labelText: 'Buscar alumna',
            suffixIcon: IconButton(
              icon: const Icon(Icons.search),
              onPressed: _busy ? null : () => _load(),
            ),
          ),
        ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar'),
            onPressed: _busy ? null : () => _load(_page),
          ),
        ),
        if (_busy) const LinearProgressIndicator(),
        if (_error != null)
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (_loaded && _rows.isEmpty)
          const Text('No hay pagos registrados en esta consulta.'),
        for (final row in _rows)
          Card.outlined(
            margin: const EdgeInsets.only(top: 12),
            child: InkWell(
              onTap: _busy ? null : () => _open(row),
              borderRadius: BorderRadius.circular(12),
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
                    Text(row['concept']),
                    Text(row['method_name']),
                    const SizedBox(height: 12),
                    Text(
                      _money(row['amount']),
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    const SizedBox(height: 10),
                    ChargeStatusBadge(
                      status: row['status'],
                      label: row['status_name'],
                    ),
                    RefundSummaryNote(payment: row),
                    const SizedBox(height: 12),
                    Text('Registrado: ${row['registered_at_display']}'),
                    const SizedBox(height: 8),
                    const Row(
                      mainAxisAlignment: MainAxisAlignment.end,
                      children: [
                        Text('Ver detalle'),
                        Icon(Icons.chevron_right),
                      ],
                    ),
                  ],
                ),
              ),
            ),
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

class _PaymentDetailPage extends StatefulWidget {
  const _PaymentDetailPage({
    required this.accessToken,
    required this.selected,
    this.clientFactory,
  });
  final String accessToken;
  final Map<String, dynamic> selected;
  final http.Client Function()? clientFactory;
  @override
  State<_PaymentDetailPage> createState() => _PaymentDetailPageState();
}

class _PaymentDetailPageState extends State<_PaymentDetailPage> {
  late final http.Client _client;
  Map<String, dynamic>? _payment;
  String? _error;
  bool _busy = false, _expired = false;
  bool get _active =>
      mounted && !_expired && (ModalRoute.of(context)?.isCurrent ?? false);
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    _payment = null;
    super.dispose();
  }

  Future<void> _load() async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _payment = null;
      _error = null;
    });
    try {
      final selected = widget.selected;
      final data = await _get(
        _client,
        widget.accessToken,
        '/api/pagos/historial/${selected['source']}/${selected['id']}/',
      );
      if (!mounted || !_active) return;
      final row = data['payment'];
      if (!_valid(row) ||
          row['id'] != selected['id'] ||
          row['source'] != selected['source'] ||
          row['charge_id'] != selected['charge_id'] ||
          row['amount'] != selected['amount'] ||
          (row['bank_reference'] != null && row['bank_reference'] is! String)) {
        throw const FormatException();
      }
      setState(() => _payment = Map<String, dynamic>.from(row));
    } catch (error) {
      if (!mounted || !_active) return;
      if (error is _Failure && error.status == 401) {
        _expired = true;
        Navigator.pop(context, true);
        return;
      }
      setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final row = _payment;
    return Scaffold(
      appBar: AppBar(title: const Text('Detalle del pago')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (_error != null)
            Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          if (row != null) ...[
            Text(
              _payment!['is_test'] == true
                  ? 'Registro de prueba de Club Ayüwn'
                  : 'Registro de pago real de Club Ayüwn',
            ),
            const SizedBox(height: 16),
            Text(
              row['student_name'],
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const SizedBox(height: 12),
            Text(row['concept']),
            Text('Período del concepto: ${billingMonthName(row['period'])}'),
            Text('Mes de cobro: ${billingMonthName(row['collection_month'])}'),
            const SizedBox(height: 16),
            Text(
              _money(row['amount']),
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const SizedBox(height: 12),
            ChargeStatusBadge(status: row['status'], label: row['status_name']),
            RefundSummaryNote(payment: row),
            const SizedBox(height: 16),
            Text('Medio: ${row['method_name']}'),
            Text('Registrado: ${row['registered_at_display']}'),
            Text(
              '${row['source'] == 'transfer' ? 'Registrado' : 'Confirmado'} por: ${row['registered_by_name']}',
            ),
            if (row['received_on'] is String)
              Text(
                'Fecha de recepción: ${(row['received_on'] as String).split('-').reversed.join('/')}',
              ),
            if (row['bank_reference'] is String)
              Text('Referencia bancaria: ${row['bank_reference']}'),
            const SizedBox(height: 16),
            Text('Referencia interna: ${row['id']}'),
            if (row['source'] == 'flow' && row['refund_summary'] != null) ...[
              const SizedBox(height: 16),
              OutlinedButton.icon(
                icon: const Icon(Icons.assignment_return),
                label: Text(
                  row['can_register_refund'] == true
                      ? 'Consultar o registrar devoluciones'
                      : 'Ver devoluciones',
                ),
                onPressed: _busy
                    ? null
                    : () async {
                        final expired = await Navigator.of(context).push<bool>(
                          MaterialPageRoute(
                            builder: (_) => PaymentRefundsPage(
                              accessToken: widget.accessToken,
                              payment: row,
                              clientFactory: widget.clientFactory,
                            ),
                          ),
                        );
                        if (!mounted || !context.mounted) return;
                        if (expired == true) {
                          _expired = true;
                          _payment = null;
                          Navigator.pop(context, true);
                          return;
                        }
                        await _load();
                      },
              ),
            ],
          ],
          const SizedBox(height: 16),
          OutlinedButton.icon(
            onPressed: _busy ? null : _load,
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar detalle'),
          ),
        ],
      ),
    );
  }
}
