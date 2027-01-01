# Linked Bill Documents 0.2.4

- Correzione prima consegna reale Duferco (01/01/2027): i link di
  tracciamento nella mail arrivano in HTTP
  (`http://urlNNNN.dufercoenergia.com/...`) e venivano scartati dal
  filtro host, che accetta solo HTTPS, prima della conversione a
  HTTPS. Ora i link vengono prima normalizzati e poi filtrati, in
  tutti i percorsi di estrazione (testo evento, corpo scaricato,
  parte HTML).
- Test di regressione con il link HTTP reale Duferco.
