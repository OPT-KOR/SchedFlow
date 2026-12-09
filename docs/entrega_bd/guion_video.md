# Guion del video · Evidencia final de la base de datos

Narración usada en `SchedFlow_BD_evidencia.mp4` (voz sintética local). Si el equipo quiere regrabar la voz, puede leer este texto escena por escena sobre el mismo video.

## 1. SchedFlow · Evidencia final de la base de datos

Hola. Somos el equipo OPT-KOR, y este video es la evidencia final de la base de datos de SchedFlow, nuestro agente de agenda para negocios de servicios. Vamos a mostrar el diseño de la base, cómo se conectan las interfaces con ella, y cómo cada operación cambia de verdad los datos guardados.

## 2. Cómo se conecta todo

La base de datos es SQLite y vive en un solo archivo. La aplicación, escrita en Python, se conecta con el módulo sqlite3. Durante el video verás dos paneles: a la izquierda, las interfaces del sistema; a la derecha, una consola SQL que abre el mismo archivo con su propia conexión, sin pasar por la aplicación. Así comprobamos el antes y el después de cada operación directamente en la base.

## 3. Diagrama entidad-relación actualizado

Este es el diagrama entidad relación actualizado. La tabla central es citas: cada cita pertenece a un cliente, a un servicio y a un recurso, es decir, la persona que atiende. Servicios y recursos tienen una relación de muchos a muchos a través de la tabla recurso servicio. Cada recurso tiene reglas de disponibilidad, excepciones y eventos. También están la lista de espera, las citas recurrentes y el historial de citas, que llenan automáticamente los disparadores. Abajo quedan las tablas sin relaciones: la configuración del negocio, las tareas, los correos salientes y las bitácoras del agente.

## 4. Estructura final, llaves y restricciones

Empezamos por la estructura final. En la consola consultamos el catálogo de la base: diecinueve tablas, cuatro vistas, nueve disparadores y tres índices. Con PRAGMA foreign key list vemos las cuatro llaves foráneas de citas: hacia clientes, servicios, recursos y citas recurrentes. Y aquí está la definición de la tabla, con su llave primaria, sus campos obligatorios y las restricciones CHECK sobre el estado de la cita y sobre las fechas.

## 5. Registro de nuevos datos (INSERT)

Primera operación: registro de nuevos datos. Antes, la tabla clientes tiene cinco registros. En el panel Base de datos capturamos a Ricardo Navarro con su correo y su teléfono, y presionamos Registrar. La interfaz lo confirma. En la consola repetimos la misma consulta, y ahí está el cliente número seis, ya guardado en el archivo. El teléfono quedó normalizado, sin espacios.

## 6. Consulta y visualización (SELECT sobre una vista)

Consulta y visualización. La pestaña Agenda muestra las citas con el nombre del cliente, el servicio y quién atiende. Esa información sale de la vista agenda, que une cuatro tablas, y el día de la semana lo calcula una función definida por nosotros. En la consola consultamos la misma vista y obtenemos los mismos registros.

## 7. Actualización de registros (UPDATE)

Actualización de registros existentes. Antes del cambio, el cliente seis tiene este correo y este teléfono. Desde la interfaz presionamos Editar, corregimos los dos datos y guardamos. La consulta posterior confirma que el mismo registro, con el mismo identificador, ahora tiene los datos nuevos.

## 8. Validación de datos y manejo de errores

Ahora, validación de datos y manejo de errores. Intentamos registrar a otra persona con un correo que ya existe. La base lo rechaza por la restricción UNIQUE, y la interfaz traduce el error a un mensaje claro, mostrando también el error original de SQLite. Si el correo no tiene arroba, lo detiene un disparador de la base; y si falta el nombre, lo detiene la validación de la propia aplicación. En la consola confirmamos que no se agregó ningún registro.

## 9. Restricción CHECK en servicios

En servicios, una duración de cero minutos viola la restricción CHECK de la tabla, así que la base no la acepta. Corregimos la duración a sesenta minutos, y el servicio Tinte queda registrado. La consola muestra el nuevo servicio con su precio.

## 10. Eliminación de registros, cuando corresponde (DELETE)

Eliminación de registros, cuando corresponde. Ricardo no tiene citas, así que se puede borrar: confirmamos, y la consola muestra que la fila desapareció. En cambio, María López tiene citas. Si intentamos eliminarla, la llave foránea de citas lo impide, y sus citas siguen intactas. Así la base nunca deja citas huérfanas.

## 11. Chat del cliente: agendar una cita (INSERT en una transacción)

Ahora, las operaciones desde el chat, que es la interfaz principal para los clientes. Antes hay cinco citas y no existe ningún cliente Carlos. Carlos pide un corte el viernes a las cuatro de la tarde, da su correo y confirma. En una sola transacción, la aplicación crea al cliente y su cita; si algo fallara, no se guardaría nada. La consola muestra la cita seis en la agenda, y al nuevo cliente.

## 12. Chat: reprogramar la cita (UPDATE + disparador de historial)

Para actualizar, Carlos pide mover su cita al sábado a las once. Antes, la cita seis empieza el viernes a las veintidós horas UTC, que son las cuatro de la tarde en México. Después de confirmar, el mismo registro cambia de horario. Y sin que la aplicación lo pida, el disparador de historial registró la creación y la reprogramación, con el horario anterior y el nuevo.

## 13. Chat: cancelar la cita (baja lógica)

Cancelar una cita es una baja lógica: no se borra la fila, sólo cambia su estado a cancelada. Así se conservan el historial y las estadísticas. El disparador agregó un tercer movimiento, y la vista de resumen ya cuenta una cita de corte cancelada.

## 14. Chat del dueño: tareas (INSERT y UPDATE)

El dueño del negocio también maneja sus pendientes desde el chat. Antes hay tres tareas. Pide anotar una tarea para el lunes, y la consola muestra la tarea cuatro con su fecha de vencimiento. Luego le cambia el nombre, y el mismo registro se actualiza.

## 15. Chat del dueño: borrar una tarea (DELETE)

Por último, la borra. Aquí sí es una eliminación física: el agente pide confirmación, y al confirmar, la fila desaparece de la tabla tareas.

## 16. Disparadores (triggers)

Ahora, los temas del semestre. Primero, disparadores: tenemos nueve. El más importante evita que dos citas del mismo recurso se traslapen. Si intentamos insertar directamente una copia de la cita uno, la base la rechaza con el error cita traslapada, aunque el dato no venga de la aplicación. Otro disparador impide tareas con título vacío. Así, las reglas de negocio quedan protegidas en la propia base de datos.

## 17. Transacciones (BEGIN · COMMIT · ROLLBACK)

Segundo, transacciones. En la consola abrimos una transacción e insertamos un cliente de prueba; dentro de ella ya se cuentan siete clientes. Al hacer ROLLBACK, el cambio se deshace y volvemos a seis. La aplicación usa el mismo mecanismo: su método tx abre BEGIN IMMEDIATE, y si cualquier paso falla, hace ROLLBACK. Por eso un cliente y su cita se guardan juntos, o no se guardan.

## 18. Vistas y consultas con funciones

Tercero, vistas y consultas con funciones. Tenemos cuatro vistas. La de resumen de servicios usa COUNT, SUM, COALESCE y ROUND para calcular, por servicio, las citas agendadas, las canceladas y el ingreso estimado; el panel de servicios la usa directamente. También consultamos la carga de trabajo de cada persona con funciones de agregado, y extraemos el dominio del correo con funciones de texto.

## 19. Funciones definidas por el usuario

Cuarto, funciones definidas por el usuario. SQLite no tiene CREATE FUNCTION, así que las escribimos en Python y las registramos en cada conexión con create function. Hora local convierte la hora UTC guardada a la hora de México, y día semana devuelve el nombre del día en español. Se usan como cualquier función nativa dentro del SQL.

## 20. Usuarios, roles y privilegios

Quinto, usuarios, roles y privilegios. SQLite no tiene GRANT, así que usamos su mecanismo de autorización por conexión: antes de ejecutar cada sentencia, la base pregunta si el rol tiene permiso. Con el rol lector, consultar la tabla clientes está prohibido, pero sí puede leer la vista de agenda, y no puede borrar nada. El rol operador puede insertar, pero no eliminar ni borrar tablas. Sólo el administrador puede hacerlo.

## 21. Conectividad desde un lenguaje de programación (Python)

Sexto, conectividad desde un lenguaje de programación. La clase Database abre la conexión con sqlite3 punto connect, activa las llaves foráneas, registra las funciones, crea el esquema, y ofrece métodos con consultas parametrizadas, que evitan la inyección SQL. Los servicios de Python y la API usan esa clase, y las interfaces web se comunican con la API.

## 22. Persistencia: reiniciar el servidor

Para terminar, persistencia. Detenemos por completo el servidor de la aplicación y lo volvemos a iniciar. Al recargar el panel, los clientes siguen ahí, incluido Carlos, porque la información no está en memoria: está guardada en el archivo de la base de datos.

## 23. Resumen

En resumen: mostramos el diagrama y la estructura final; el registro, la consulta, la actualización y la eliminación desde las interfaces; y la validación de datos con mensajes claros. En cada caso comprobamos el impacto directo en la base. Además aplicamos disparadores, transacciones, vistas, consultas con funciones, funciones definidas por el usuario, roles y privilegios, y conectividad desde Python. Gracias por su atención.

