"""Núcleo de lenguajes autómatas de SchedFlow.

Módulos:
  text        normalización de texto
  formats     expresiones regulares de validación (RF-03)
  nfa_dfa     AFN con transiciones ε, construcción de subconjuntos AFN→AFD
  vocab       vocabularios (patrones de intención, días, meses, números)
  lexer       analizador léxico (tokens por expresiones regulares)
  intent      AFD que clasifica la intención (RF-02)
  recurrence  AFD a nivel de tokens para recurrencias ("todos los martes")
  transducer  transductor de estados finitos: fechas/horas relativas → ISO
  pda         autómata de pila + analizador descendente recursivo (JSON del LLM)
  fsm         máquinas de estados de cada flujo de conversación (RF-04)
  policy      autómata de políticas de escritura
  arbiter     decisión entre el AFD y el modelo local (símbolos ALTA/MEDIA/BAJA)
  commands    gramática libre de contexto de los comandos /tarea, /estado...
"""
