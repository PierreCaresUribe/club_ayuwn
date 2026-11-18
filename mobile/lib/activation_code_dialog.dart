import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

class ActivationCodeData {
  const ActivationCodeData(
    this.code,
    this.expiresAtDisplay, {
    this.invitationUrl,
    this.qrPng,
    this.localOnly = false,
  });
  final String code;
  final String expiresAtDisplay;
  final String? invitationUrl;
  final Uint8List? qrPng;
  final bool localOnly;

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
        if (value['invitation'] case {
          'version': 1,
          'url': final String url,
          'qr_png': final String png,
          'local_only': final bool localOnly,
        }) {
          final uri = Uri.tryParse(url);
          if (uri == null ||
              uri.host.isEmpty ||
              uri.userInfo.isNotEmpty ||
              uri.path != '/activar/' ||
              uri.hasQuery ||
              !uri.hasFragment ||
              url.length > 2048 ||
              png.length > 131072 ||
              !(uri.scheme == 'https' ||
                  (localOnly &&
                      uri.scheme == 'http' &&
                      [
                        '10.0.2.2',
                        '127.0.0.1',
                        'localhost',
                      ].contains(uri.host)))) {
            throw const FormatException('Invitación inválida.');
          }
          final bytes = base64Decode(png);
          if (bytes.length < 24 ||
              ![137, 80, 78, 71, 13, 10, 26, 10].asMap().entries.every(
                (entry) => bytes[entry.key] == entry.value,
              )) {
            throw const FormatException('QR inválido.');
          }
          return ActivationCodeData(
            code,
            display,
            invitationUrl: url,
            qrPng: bytes,
            localOnly: localOnly,
          );
        }
        if (value['invitation'] != null)
          throw const FormatException('Invitación inválida.');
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
      title: const Text('Invitación de activación'),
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
            if (activation.qrPng case final png?) ...[
              const SizedBox(height: 16),
              Image.memory(
                png,
                width: 220,
                height: 220,
                fit: BoxFit.contain,
                semanticLabel: 'QR personal de activación',
                filterQuality: FilterQuality.none,
              ),
              const SizedBox(height: 12),
              const Text(
                'Escanea el QR o abre el enlace para elegir tu contraseña. Ambos usan la misma invitación.',
              ),
              if (activation.localOnly) ...[
                const SizedBox(height: 8),
                const Text(
                  'Invitación de prueba: disponible solo en este emulador.',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
              ],
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: () async {
                  await Clipboard.setData(
                    ClipboardData(text: activation.invitationUrl!),
                  );
                  if (dialogContext.mounted) {
                    ScaffoldMessenger.of(dialogContext).showSnackBar(
                      const SnackBar(
                        content: Text(
                          'Enlace copiado. Compártelo solo con la persona titular.',
                        ),
                      ),
                    );
                  }
                },
                icon: const Icon(Icons.link_outlined),
                label: const Text('Copiar enlace de activación'),
              ),
              const SizedBox(height: 12),
              const Text('También puedes usar este código desde la app:'),
            ],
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
