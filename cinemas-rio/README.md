# Cinemas do Rio

Programação dos cinemas do município do Rio de Janeiro, lida nos sites do Grupo Estação e do Cinesystem.

- `index.html`: a página.
- `data/programacao.json`: os horários, reescritos pelo robô.
- `scripts/atualizar.py`: o robô que lê os sites. Para incluir outra fonte, escreva uma função como `estacao()` e acrescente-a em `FONTES`.
- `.github/workflows/atualizar.yml`: roda o robô quatro vezes por dia e publica o site.

Para atualizar na hora: aba Actions, "Atualizar programação", "Run workflow".
