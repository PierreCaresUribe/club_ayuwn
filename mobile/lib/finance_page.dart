import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'extraordinary_charges_page.dart';
import 'flow_review_page.dart';
import 'monthly_charges_page.dart';
import 'payment_history_page.dart';
import 'tariffs_page.dart';

/// Administrative entry only. Opening it never emits a charge or starts a payment.
/// Each existing financial screen keeps its own forms, requests and safeguards.
class FinancePage extends StatefulWidget {
  const FinancePage({super.key, required this.accessToken, this.clientFactory});
  final String accessToken;
  final http.Client Function()? clientFactory;

  @override
  State<FinancePage> createState() => _FinancePageState();
}

class _FinancePageState extends State<FinancePage> {
  bool _opening = false;

  Future<void> _open(Widget page) async {
    if (_opening) return;
    setState(() => _opening = true);
    final expired = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (_) => page));
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    setState(() => _opening = false);
  }

  Widget _entry(
    String title,
    String description,
    IconData icon,
    Widget Function() page,
  ) => Card.outlined(
    margin: const EdgeInsets.only(bottom: 12),
    clipBehavior: Clip.antiAlias,
    child: ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
      leading: Icon(icon, color: Theme.of(context).colorScheme.primary),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Padding(
        padding: const EdgeInsets.only(top: 4),
        child: Text(description),
      ),
      trailing: const Icon(Icons.chevron_right),
      onTap: _opening ? null : () => _open(page()),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
    appBar: AppBar(title: const Text('Finanzas')),
    body: SafeArea(
      top: false,
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 960),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              Text(
                'Cobros y pagos del club',
                style: Theme.of(context).textTheme.headlineSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              const Text(
                'Configura los montos, administra los cobros y consulta los pagos registrados.',
              ),
              const SizedBox(height: 24),
              _entry(
                'Mensualidades',
                'Emite y consulta los cobros periódicos.',
                Icons.receipt_long_outlined,
                () => MonthlyChargesPage(
                  accessToken: widget.accessToken,
                  clientFactory: widget.clientFactory,
                  showRelatedLinks: false,
                ),
              ),
              _entry(
                'Cobros extraordinarios',
                'Conceptos puntuales y montos autorizados.',
                Icons.note_add_outlined,
                () => ExtraordinaryChargesPage(
                  accessToken: widget.accessToken,
                  clientFactory: widget.clientFactory,
                ),
              ),
              _entry(
                'Tarifas mensuales',
                'Montos por grupo y excepciones individuales.',
                Icons.price_change_outlined,
                () => TariffsPage(
                  accessToken: widget.accessToken,
                  clientFactory: widget.clientFactory,
                ),
              ),
              _entry(
                'Pagos registrados',
                'Historial, detalle y devoluciones registradas.',
                Icons.payments_outlined,
                () => PaymentHistoryPage(
                  accessToken: widget.accessToken,
                  clientFactory: widget.clientFactory,
                ),
              ),
              const SizedBox(height: 12),
              Text(
                'Revisión de pagos',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 8),
              _entry(
                'Intentos de Flow',
                'Comprueba el estado de las operaciones electrónicas.',
                Icons.manage_search,
                () => FlowReviewPage(
                  accessToken: widget.accessToken,
                  clientFactory: widget.clientFactory,
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}
