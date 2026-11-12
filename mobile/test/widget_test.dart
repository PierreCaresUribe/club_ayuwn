import 'package:club_ayuwn/main.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('Muestra el formulario de inicio de sesión', (tester) async {
    await tester.pumpWidget(const MyApp());

    expect(find.text('Usuario'), findsOneWidget);
    expect(find.text('Contraseña'), findsOneWidget);
    expect(find.text('Iniciar sesión'), findsOneWidget);
  });
}
