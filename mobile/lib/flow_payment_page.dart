import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';

import 'api_config.dart';
import 'request_id.dart';

typedef FlowLauncher = Future<bool> Function(Uri);

enum FlowPaymentExit { refresh, expired }

Future<bool> launchFlowBrowser(Uri uri) =>
    launchUrl(uri, mode: LaunchMode.externalApplication);

Uri validateFlowCheckout(String value, {String environment = 'sandbox'}) {
  if (!{'sandbox', 'production'}.contains(environment))
    throw const FormatException();
  final uri = Uri.parse(value);
  if (uri.scheme != 'https' ||
      uri.host !=
          (environment == 'production' ? 'www.flow.cl' : 'sandbox.flow.cl') ||
      uri.userInfo.isNotEmpty ||
      uri.hasPort ||
      uri.hasFragment ||
      uri.queryParametersAll.length != 1 ||
      uri.queryParametersAll['token']?.length != 1 ||
      !RegExp(r'^[A-Za-z0-9_-]{16,512}$')
          .hasMatch(uri.queryParameters['token'] ?? '')) {
    throw const FormatException('Destino de pago no válido');
  }
  return uri;
}

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

class FlowPaymentPage extends StatefulWidget {
  const FlowPaymentPage({
    super.key,
    required this.accessToken,
    required this.charge,
    required this.remember,
    this.draft,
    this.clientFactory,
    this.launcher,
    this.openBrowserOnTap = kIsWeb,
  });
  final String accessToken;
  final Map<String, dynamic> charge;
  final Map<String, dynamic>? draft;
  final ValueChanged<Map<String, dynamic>?> remember;
  final http.Client Function()? clientFactory;
  final FlowLauncher? launcher;
  // Browsers require the URL launch directly in a click, without awaiting HTTP.
  final bool openBrowserOnTap;
  @override
  State<FlowPaymentPage> createState() => _FlowPaymentPageState();
}

class _FlowPaymentPageState extends State<FlowPaymentPage>
    with WidgetsBindingObserver {
  late final http.Client _client;
  final _email = TextEditingController();
  final _form = GlobalKey<FormState>();
  Map<String, dynamic>? _order;
  Map<String, Object?>? _body;
  String? _orderId, _error;
  bool _busy = false,
      _denied = false,
      _expired = false,
      _webOpenAllowed = false,
      _waitingBrowser = false,
      _resumeQueued = false;
  static const _states = {
    'creating',
    'unknown',
    'pending',
    'review',
    'paid',
    'excess',
    'rejected',
    'cancelled',
  };
  bool get _active =>
      mounted &&
      !_expired &&
      !_denied &&
      (ModalRoute.of(context)?.isCurrent ?? false);

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    WidgetsBinding.instance.addObserver(this);
    final draft = widget.draft;
    if (draft?['body'] is Map) {
      _body = Map<String, Object?>.from(draft!['body']);
      _email.text = _body!['email'] as String;
    }
    _orderId = draft?['order_id'] as String?;
    if (_orderId != null)
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _run(_loadExisting);
      });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _client.close();
    _email.dispose();
    _order = null;
    _body = null;
    _orderId = null;
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        _waitingBrowser &&
        mounted &&
        !_expired &&
        !_denied) {
      _waitingBrowser = false;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!_active ||
            WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed)
          return;
        if (_busy) {
          _resumeQueued = true;
        } else {
          _run(_verify);
        }
      });
      WidgetsBinding.instance.scheduleFrame();
    }
  }

  void _remember() {
    if (_active) {
      widget.remember({
        'body': _body,
        if (_orderId != null) 'order_id': _orderId,
      });
    }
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
    if (![200, 201, 202].contains(response.statusCode))
      throw _Failure(response.statusCode);
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (data is! Map<String, dynamic>) throw const FormatException();
    return data;
  }

  void _accept(Map<String, dynamic> data, {bool allowWebOpen = true}) {
    final order = data['order'];
    if (order is! Map<String, dynamic> ||
        order['id'] is! String ||
        !RegExp(
          r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
        ).hasMatch(order['id']) ||
        order['charge_id'] != widget.charge['id'] ||
        order['kind'] != (widget.charge['kind'] ?? 'monthly') ||
        order['amount'] is! int ||
        order['amount'] <= 0 ||
        order['amount'] != widget.charge['amount'] ||
        order['currency'] != 'CLP' ||
        order['environment'] != _environment ||
        order['is_test'] != !_real ||
        (_real &&
            (order['merchant_name'] != widget.charge['flow_merchant_name'])) ||
        !_states.contains(order['state']) ||
        order['state_name'] is! String ||
        order['expires_at_display'] is! String ||
        (_orderId != null && order['id'] != _orderId) ||
        (order['checkout_url'] != null && order['checkout_url'] is! String)) {
      throw const FormatException();
    }
    if (order['checkout_url'] != null)
      validateFlowCheckout(order['checkout_url'], environment: _environment);
    if (!_active) return;
    setState(() {
      _order = Map<String, dynamic>.from(order);
      _orderId = order['id'];
      _webOpenAllowed = allowWebOpen;
    });
    if ({'paid', 'excess'}.contains(order['state'])) {
      _body = null;
      _email.clear();
      widget.remember(null);
    } else {
      _remember();
    }
  }

  Future<void> _loadExisting() async {
    final data = await _request('GET', '/api/pagos/flow/ordenes/$_orderId/');
    if (_active) _accept(data);
  }

  bool get _real => widget.charge['flow_environment'] == 'production';
  String get _environment => _real ? 'production' : 'sandbox';

  Future<void> _create() async {
    if (_body == null) {
      if (!_form.currentState!.validate()) return;
      if (_real) {
        final merchant = widget.charge['flow_merchant_name'];
        if (merchant is! String ||
            merchant.trim().isEmpty ||
            widget.charge['amount'] < 351 ||
            widget.charge['amount'] > 1000)
          throw const FormatException();
        final accepted = await showDialog<bool>(
          context: context,
          builder: (dialogContext) => AlertDialog(
            title: const Text('Continuar con un pago real'),
            content: Text(
              'Este cobro es de dinero real: \$${widget.charge['amount']} CLP. Comercio receptor: $merchant. Flow puede aplicar una comisión al receptor. El pago se completa en su página segura.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext, false),
                child: const Text('Cancelar'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(dialogContext, true),
                child: const Text('Continuar a Flow real'),
              ),
            ],
          ),
        );
        if (!_active || accepted != true) return;
      }
      _body = {'request_id': newRequestId(), 'email': _email.text.trim()};
      if (_real) _body!['confirm_real_payment'] = true;
      _remember();
    }
    final data = await _request(
      'POST',
      '/api/cobros/${widget.charge['kind'] ?? 'monthly'}/${widget.charge['id']}/orden-flow/',
      _body,
    );
    if (!_active) return;
    _accept(data);
    if (!widget.openBrowserOnTap &&
        _order?['state'] == 'pending' &&
        _order?['checkout_url'] != null)
      await _launch();
  }

  Future<bool> _verify() async {
    if (_orderId == null) return false;
    _webOpenAllowed = false;
    final data = await _request(
      'POST',
      '/api/pagos/flow/ordenes/$_orderId/consultar/',
      {},
    );
    if (!_active) return false;
    if (data['verification_confirmed'] is! bool) throw const FormatException();
    _accept(data, allowWebOpen: data['verification_confirmed'] == true);
    if (data['verification_confirmed'] != true) {
      setState(
        () => _error = 'No se pudo confirmar la última consulta. Conservamos el estado registrado; vuelve a comprobarlo.',
      );
      return false;
    }
    return true;
  }

  Future<void> _launch() async {
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    if (!_active ||
        (widget.openBrowserOnTap && !_webOpenAllowed) ||
        (lifecycle != null && lifecycle != AppLifecycleState.resumed) ||
        _order?['state'] != 'pending' ||
        _order?['checkout_url'] == null)
      return;
    final uri = validateFlowCheckout(
      _order!['checkout_url'],
      environment: _environment,
    );
    _waitingBrowser = true;
    try {
      final opened = await (widget.launcher ?? launchFlowBrowser)(uri);
      if (!opened) throw const FormatException();
    } catch (_) {
      _waitingBrowser = false;
      if (mounted)
        setState(
          () => _error = 'No pudimos abrir el navegador. Conservamos la orden; puedes volver a abrir Flow.',
        );
    }
  }

  Future<void> _openExisting() async {
    if (await _verify()) await _launch();
  }

  Future<void> _run(Future<dynamic> Function() work) async {
    if (_busy || !_active) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await work();
    } catch (error) {
      if (!_active) return;
      final status = error is _Failure ? error.status : null;
      if (status == 401) {
        _expired = true;
        _order = null;
        _body = null;
        _email.clear();
        widget.remember(null);
        Navigator.of(context).pop(FlowPaymentExit.expired);
        return;
      }
      if (status == 403 || status == 404) {
        _denied = true;
        _order = null;
        _body = null;
        _orderId = null;
        _email.clear();
        widget.remember(null);
      } else if (status == 400 && _orderId == null) {
        _body = null;
        widget.remember(null);
      }
      setState(
        () => _error = status == 403 || status == 404
            ? 'Ya no tienes autorización para consultar este pago.'
            : status == 409
            ? 'Ya existe una orden pendiente o cambió el cobro. Actualiza Mis cobros o consulta a Administración antes de intentar otro pago.'
            : status == 400
            ? 'Revisa el correo ingresado antes de continuar.'
            : 'No pudimos confirmar el resultado. No inicies otro pago: comprueba el estado o reintenta el mismo envío.',
      );
    } finally {
      if (mounted && !_expired) {
        setState(() => _busy = false);
        if (_resumeQueued && !_denied) {
          _resumeQueued = false;
          _run(_verify);
        }
      }
    }
  }

  void _newAttempt() {
    if (_busy || !{'rejected', 'cancelled'}.contains(_order?['state'])) return;
    setState(() {
      _order = null;
      _orderId = null;
      _body = null;
      _error = null;
    });
    widget.remember(null);
  }

  @override
  Widget build(BuildContext context) {
    final state = _order?['state'];
    final blocked = _busy || _expired || _denied;
    return Scaffold(
      appBar: AppBar(
        title: Text(_real ? 'Pago real con Flow' : 'Pago de prueba'),
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (!_denied) ...[
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Text(
                  _real
                      ? 'Flow real · Este cobro mueve dinero real. Comercio receptor: ${widget.charge['flow_merchant_name']}.'
                      : 'Flow Sandbox · Prueba sin dinero real. No ingreses datos de una tarjeta real.',
                ),
              ),
            ),
            const SizedBox(height: 16),
            Text(
              widget.charge['student_name'],
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 8),
            Text(widget.charge['concept'] ?? 'Mensualidad ordinaria'),
            const SizedBox(height: 8),
            Text(
              '\$${'${widget.charge['amount']}'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP',
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const SizedBox(height: 20),
            if (_order == null)
              Form(
                key: _form,
                child: Column(
                  children: [
                    TextFormField(
                      controller: _email,
                      enabled: !blocked && _body == null,
                      keyboardType: TextInputType.emailAddress,
                      autocorrect: false,
                      maxLength: 254,
                      decoration: const InputDecoration(
                        labelText: 'Tu correo para este pago',
                        helperText: 'Si ya hay un intento pendiente, se conservarán sus datos.',
                        helperMaxLines: 2,
                      ),
                      validator: (value) =>
                          RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
                              .hasMatch(value?.trim() ?? '')
                          ? null
                          : 'Ingresa un correo válido.',
                    ),
                    const SizedBox(height: 16),
                    FilledButton(
                      onPressed: blocked ? null : () => _run(_create),
                      child: Text(
                        _body == null
                            ? (_real
                                  ? 'Continuar con Flow real'
                                  : 'Continuar con Flow')
                            : 'Reintentar el mismo envío',
                      ),
                    ),
                  ],
                ),
              ),
            if (_order != null) ...[
              Text(
                _order!['state_name'],
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 12),
              if (state == 'paid')
                Text(
                  _real
                      ? 'El servidor confirmó el pago real con Flow. El concepto ya no se suma al pendiente.'
                      : 'El servidor confirmó este pago de prueba. El concepto ya no se suma al pendiente.',
                ),
              if (state == 'excess') ...[
                Text(
                  _order!['excess_resolution']?['closed'] == true
                      ? 'Administración registró la devolución total del excedente tras verificarla en Flow. No se generó otro abono.'
                      : 'Se recibió un pago excedente. Administración debe conciliarlo; no vuelvas a pagar este cobro.',
                ),
                if (_order!['excess_resolution'] is Map)
                  Text(
                    'Devuelto del excedente: \$${_order!['excess_resolution']['refunded_amount']} CLP',
                  ),
              ],
              if ({'creating', 'unknown', 'review'}.contains(state))
                const Text(
                  'No inicies otro pago. Conservamos este intento para comprobar su resultado.',
                ),
              if (state == 'pending')
                const Text(
                  'El pago todavía no está confirmado. Volver del navegador no demuestra que se haya pagado.',
                ),
              if (state == 'pending' && _order!['checkout_url'] != null)
                OutlinedButton.icon(
                  onPressed:
                      blocked || (widget.openBrowserOnTap && !_webOpenAllowed)
                      ? null
                      : () => _run(
                          widget.openBrowserOnTap ? _launch : _openExisting,
                        ),
                  icon: const Icon(Icons.open_in_browser),
                  label: Text(
                    widget.openBrowserOnTap
                        ? 'Abrir Flow'
                        : 'Abrir Flow de nuevo',
                  ),
                ),
              if (widget.openBrowserOnTap &&
                  state == 'pending' &&
                  _order!['checkout_url'] != null)
                const Text(
                  'Pulsa Abrir Flow para continuar en una pestaña nueva. Al volver, comprueba el estado del mismo pago.',
                ),
              if (!{'paid', 'excess'}.contains(state))
                OutlinedButton.icon(
                  onPressed: blocked ? null : () => _run(_verify),
                  icon: const Icon(Icons.refresh),
                  label: const Text('Comprobar estado'),
                ),
              if ({'rejected', 'cancelled'}.contains(state))
                TextButton(
                  onPressed: blocked ? null : _newAttempt,
                  child: const Text('Nuevo intento'),
                ),
            ],
          ],
          if (_busy)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 16),
              child: LinearProgressIndicator(),
            ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          const SizedBox(height: 16),
          TextButton(
            onPressed: () => Navigator.pop(context, FlowPaymentExit.refresh),
            child: const Text('Volver a Mis cobros'),
          ),
        ],
      ),
    );
  }
}
