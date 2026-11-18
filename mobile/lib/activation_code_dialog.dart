import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

class ActivationCodeData {
  const ActivationCodeData(this.code, this.expiresAtDisplay);
  final String code;
  final String expiresAtDisplay;

  static ActivationCodeData? read(Object? value) {
    if (value == null) return null;
    if (value case {
      'id': final String id,
      'code': final String code,
      'expires_at': final String expiresAt,
      'expires_at_display': final String display,
    }) {
      final validCode = RegExp(r'^[A-HJ-NP-Z2-9]{4}(?:-[A-HJ-NP-Z2-9]{4}){2}$');
      if (id.isNotEmpty &&
          validCode.hasMatch(code) &&
          DateTime.tryParse(expiresAt) != null &&
          display.isNotEmpty) {
        return ActivationCodeData(code, display);
      }
    }
    throw const FormatException('Datos de activación inválidos.');
  }
}

Future<void> showActivationCodeDialog(
  BuildContext context, {
  required String username,
  required ActivationCodeData activation,
}) => showDialog<void>(
  context: context,
  barrierDismissible: false,
  builder: (dialogContext) => PopScope(
    canPop: false,
    child: AlertDialog(
      title: const Text('Código de activación'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text('Usuario de acceso'),
            const SizedBox(height: 6),
            SelectableText(
              username,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 20),
            DecoratedBox(
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.primaryContainer,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    activation.code,
                    style: TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 26,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 1.5,
                      color: Theme.of(context).colorScheme.onPrimaryContainer,
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Text('Válido hasta ${activation.expiresAtDisplay}'),
            const Text('Hora del club.'),
            const SizedBox(height: 16),
            const Text(
              'Entrega el usuario y este código presencialmente, después de verificar la identidad.',
            ),
            const SizedBox(height: 12),
            const Text(
              'El código se muestra una sola vez. La persona elegirá su contraseña al activar la cuenta.',
            ),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: activation.code));
                if (dialogContext.mounted) {
                  ScaffoldMessenger.of(dialogContext).showSnackBar(
                    const SnackBar(
                      content: Text(
                        'Código copiado. Pégalo en Activar cuenta; no lo compartas con otras personas.',
                      ),
                    ),
                  );
                }
              },
              icon: const Icon(Icons.copy_outlined),
              label: const Text('Copiar código'),
            ),
            const SizedBox(height: 12),
            const Text(
              'Si necesitas otro código, podrás generarlo desde Cuentas y acceso. El anterior dejará de servir.',
            ),
          ],
        ),
      ),
      actions: [
        TextButton.icon(
          onPressed: () async {
            await Clipboard.setData(ClipboardData(text: username));
            if (dialogContext.mounted) {
              ScaffoldMessenger.of(
                dialogContext,
              ).showSnackBar(const SnackBar(content: Text('Usuario copiado.')));
            }
          },
          icon: const Icon(Icons.copy_outlined),
          label: const Text('Copiar usuario'),
        ),
        FilledButton(
          onPressed: () => Navigator.of(dialogContext).pop(),
          child: const Text('Cerrar'),
        ),
      ],
    ),
  ),
);
