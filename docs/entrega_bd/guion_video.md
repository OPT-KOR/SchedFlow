# Guion del video · Evidencia final de la base de datos

Texto de los subtítulos de `SchedFlow_BD_evidencia.mp4`. El video no lleva voz y abre con una intro animada de unos 8 s (sin texto); si el equipo quiere narrarlo, puede leer este texto escena por escena sobre el mismo video.

## 1. SchedFlow · Evidencia final de la base de datos

Hola, somos el equipo OPT-KOR. En este video les mostramos la base de datos de SchedFlow, nuestro proyecto integrador. Es un asistente de agenda, Jarvis, para negocios de servicios.

## 2. Cómo funciona SchedFlow

El usuario escribe como quiera y un modelo local, Qwen3 8B, lo traduce a nuestro lenguaje SFL. El validador lo revisa con el lexer, el AFD y las reglas; si algo no cuadra, lo rechaza o pide aclarar. Si es válido, el agente pide el «sí», y solo entonces el proyecto guarda la cita en la base de datos. En veinte pruebas con el modelo real no hubo ninguna escritura sin confirmación.

## 3. Diagrama entidad-relación actualizado

Este es nuestro diagrama entidad-relación. La tabla principal es citas, que une a un cliente, un servicio y un recurso, o sea, quien atiende. Servicios y recursos se relacionan muchos a muchos con recurso_servicio. El historial de citas lo llenan los disparadores, y abajo están las tablas sin relaciones.

## 4. Estructura final, llaves y restricciones

En total tenemos diecinueve tablas, cuatro vistas, nueve disparadores y tres índices. La tabla citas tiene cuatro llaves foráneas. En su definición se ven la llave primaria, los campos NOT NULL y los CHECK del estado y de las fechas.

## 5. Registro de nuevos datos (INSERT)

Empezamos con el registro. Antes hay cinco clientes. Damos de alta a Ricardo Navarro desde el panel, y al volver a consultar ya aparece como el cliente seis, con el teléfono guardado sin espacios.

## 6. Consulta y visualización (SELECT sobre una vista)

Para consultar, la pestaña Agenda lee la vista v_agenda, que une cuatro tablas. En la consola, la misma vista regresa los mismos cinco registros.

## 7. Actualización de registros (UPDATE)

Ahora editamos al cliente seis: le cambiamos el correo y el teléfono. La consola muestra la misma fila, con el mismo id, pero ya con los datos nuevos.

## 8. Validación de datos y manejo de errores

Luego probamos datos inválidos. Un correo repetido lo rechaza la restricción UNIQUE. Un correo sin arroba lo detiene un disparador. Y un nombre vacío lo detiene la aplicación. Al final siguen siendo seis clientes.

## 9. Restricción CHECK en servicios

En servicios, una duración de cero minutos no pasa el CHECK. Con sesenta minutos, el servicio Tinte sí se guarda.

## 10. Eliminación de registros, cuando corresponde (DELETE)

Para eliminar: Ricardo no tiene citas, así que se borra sin problema. María López sí tiene citas, y la llave foránea no deja borrarla, así que sus citas quedan intactas.

## 11. Disparadores (triggers)

Ahora, los temas del semestre. Primero, los disparadores. Si insertamos a mano una copia de la cita uno, el disparador de traslape la rechaza. Otro disparador no deja guardar tareas con título vacío.

## 12. Transacciones (BEGIN · COMMIT · ROLLBACK)

Segundo, transacciones. Abrimos una, insertamos un cliente de prueba y ya hay seis. Con ROLLBACK regresamos a cinco. La aplicación hace lo mismo con su método tx: si algo falla, no se guarda nada.

## 13. Vistas y consultas con funciones

Tercero, vistas y consultas con funciones. La vista de resumen de servicios usa COUNT, SUM, COALESCE y ROUND para sacar las citas y el ingreso estimado. También calculamos la carga de cada persona con AVG, y el dominio del correo con funciones de texto.

## 14. Funciones definidas por el usuario

Cuarto, funciones definidas por el usuario. SQLite no tiene CREATE FUNCTION, así que las programamos en Python. hora_local pasa la hora UTC a la de México, y dia_semana regresa el nombre del día.

## 15. Usuarios, roles y privilegios

Quinto, roles y privilegios. SQLite no tiene GRANT, así que usamos su autorizador. El lector solo puede consultar vistas. El operador puede insertar, pero no borrar. Y el administrador puede todo.

## 16. Conectividad desde un lenguaje de programación (Python)

Sexto, la conectividad con Python. La clase Database abre la conexión, activa las llaves foráneas y usa consultas con parámetros para evitar inyección SQL. La API y las pantallas pasan por esa clase.

## 17. Persistencia: reiniciar el servidor

Por último, la persistencia. Apagamos el servidor y lo volvemos a prender. El servicio Tinte que registramos sigue ahí, porque los datos se guardan en el archivo de la base.

## 18. Resumen

Para cerrar, esta es la lista de lo que pedía la actividad. Todo quedó cubierto: diseño, operaciones desde la interfaz, validaciones y seis temas del semestre. Gracias por su atención.
