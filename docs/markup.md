# Proposta de modernização da interface do yt-dlg

**Recomendação: manter uma única janela, com três zonas: adicionar, fila e status.** O avançado vai para uma janela de Preferências por categorias. Antes do visual, há defeitos na leitura do backend a corrigir, senão a tela nova mostrará estados errados.

> Situação: proposta, ainda não implementada. Baseada na leitura do código no commit `574ed2e` e em testes isolados do parser e do downloader. A interface não foi aberta durante a análise. Os números de linha se referem a esse commit.

## 1. Análise

### Problemas de base

Caminhos relativos a `youtube_dl_gui/`.

| Problema | Efeito para o usuário | Onde |
|---|---|---|
| Se o binário do backend não existe, o status final é **"Finished"** (testado) | Falha aparece como sucesso | `downloaders.py:346` |
| `[Merger]` e `[ExtractAudio]`, do yt-dlp, viram "Pre Processing" (testado) | Status errado. "Play" pode tentar abrir um arquivo intermediário já apagado (deduzido do código) | `downloaders.py:466` |
| `Downloading item 2 of 5` não é reconhecido, só `video 2 of 5` (testado) | O progresso da playlist some | `downloaders.py:431` |
| O erro vai só para o log | A linha mostra "Error", sem motivo | `downloaders.py:183` |
| O FFmpeg nunca é verificado | A falha só aparece no meio do processo | todo o pacote |
| Uma chave ausente no `settings.json` invalida o arquivo inteiro | **Cada preferência nova apagaria as configurações de quem atualizar** | `optionsmanager.py:435` |
| A checagem inicial procura sempre `youtube-dl`, mesmo com yt-dlp ativo | Com atualizações desativadas, pode acusar falta do backend e fechar | `app.py:140` |

### Problemas de UX

- **Dois passos para baixar:** "Add" e depois "Start", em cantos opostos.
- **Botões sem contexto:** sete ícones sem texto, sempre habilitados. "Pause" só age em itens na fila ou já pausados, nunca em um download ativo.
- **Formatos técnicos:** `mp4 [1080p] (DASH Video)` corresponde a um ID fixo do YouTube e pode vir sem áudio.
- **Preferências:** "Advanced" e "Extra" não dizem o que contêm, e "Reset" apaga tudo sem confirmar.
- **Visual:** não há `FromDIP`, os ícones são PNG de tamanho único e o tema escuro usa cores fixas.

## 2. Esboço da nova interface

### Janela principal

```text
┌─ yt-dlg ──────────────────────────────────────────────────────┐
│ ┌───────────────────────────────────────────┐                 │
│ │ Cole um ou mais links, um por linha       │  [ ⬇ Baixar ▾ ] │
│ └───────────────────────────────────────────┘                 │
│ Formato [Vídeo – até 1080p ▾]  Salvar em [~/Vídeos ▾] [Abrir] │
├───────────────────────────────────────────────────────────────┤
│ ⚠ FFmpeg não encontrado. MP3 e alta qualidade podem falhar.   │
│                                     [Localizar…] [Saiba mais] │
├───────────────────────────────────────────────────────────────┤
│ Título            Progresso       Veloc.    Restante  Status  │
│ Aula 01           ███████░░ 72%   4,1 MB/s  00:38     Baixando│
│ Playlist X (2/5)  █████████ 100%  –         –         Juntando│
│ Entrevista        ░░░░░░░░░ 0%    –         –         Na fila │
│ Clipe             –               –         –         ✕ Erro  │
│   └ detalhe da seleção: "Vídeo privado"  [Tentar de novo][Log]│
├───────────────────────────────────────────────────────────────┤
│ [Pausar] [Remover] [Abrir arquivo]     [Limpar concluídos] [⋯]│
│ 1 baixando · 1 na fila · 1 erro            [Parar tudo]   [⚙] │
└───────────────────────────────────────────────────────────────┘
```

- **Baixar** adiciona à fila e inicia. O menu ▾ oferece "Só adicionar à fila".
- **As ações seguem a seleção:** só ficam ativas quando fazem sentido.
- **Menu ⋯ e botão direito:** mover, copiar URL ou comando, recortar trecho.
- **Fila vazia:** uma frase de orientação no lugar da tabela em branco.
- **Atalhos:** `Ctrl+Enter` baixa, `Delete` remove e `Ctrl+,` abre as Preferências.

**Presets sugeridos:** Melhor qualidade · Até 1080p · Até 720p · Áudio MP3 · Áudio original · Personalizado. Usam filtros como `bestvideo[height<=1080]+bestaudio/best[height<=1080]`, sintaxe aceita pelos dois backends.

### Árvore de widgets

```text
MainFrame
└─ Panel ─ BoxSizer(VERTICAL)
   ├─ AddPanel                                 prop. 0
   │  ├─ BoxSizer(H): TextCtrl multilinha (1) + botão Baixar (0)
   │  └─ FlexGridSizer: Choice formato | ComboBox pasta (cresce) | Abrir
   ├─ wx.InfoBar                               prop. 0, oculta
   ├─ QueuePanel                               prop. 1
   │  ├─ DataViewCtrl + modelo próprio
   │  │  └─ DataViewProgressRenderer na coluna Progresso
   │  └─ DetailPanel (visível se houver erro)
   ├─ ActionBar                                prop. 0
   └─ StatusBar
```

### Preferências

`wx.Listbook` ou `wx.Treebook`, com cada página em um `ScrolledWindow`:

| Categoria | Conteúdo |
|---|---|
| **Geral** | Idioma, tema, confirmações, aviso ao concluir, desligar o computador |
| **Arquivos** | Pasta padrão, nome do arquivo com prévia, ASCII, data de modificação |
| **Formatos** | Preset padrão, qualidade de áudio, miniatura, metadados, FFmpeg |
| **Legendas e playlists** | Idiomas, incorporar, intervalo, limites de tamanho |
| **Rede e conta** | Proxy, user agent, referer, tentativas, login |
| **Avançado** | Backend e atualização, downloads simultâneos (hoje sem controle na tela), argumentos extras, HLS, logs |

"Restaurar padrões" passa a pedir confirmação e a valer por página.

### Cuidados no wxPython

- **Espaçamento:** escala única de 4/8/12/16 px, via `FromDIP()`.
- **Traduções:** evitar larguras fixas, permitir quebra e testar em alemão e russo. Os status da fila hoje aparecem em inglês e precisam passar por `_()`.
- **Ícones:** SVG com `wx.BitmapBundle`, o que exige wxPython 4.2. O mínimo atual é 4.0.7.
- **Temas:** no GTK e no macOS, seguir o sistema. No Windows, manter o escuro manual como opção, pois a série 4.2 não oferece modo escuro nativo.
- **Status:** nunca só por cor, sempre com texto ou ícone.
- **Wayland:** o app prefere X11 (`GDK_BACKEND=x11,wayland` em `__init__.py`) e só usa o Wayland nativo sem XWayland, o que pode borrar a tela em escala fracionada. Vale testar sem isso.

### Mensagens de erro

| Situação | Onde aparece | Ação |
|---|---|---|
| FFmpeg ausente | `InfoBar`, e de novo ao escolher preset que precisa dele | Localizar |
| Backend ausente | `InfoBar`, bloqueia Baixar | Instalar agora |
| Falha em um item | Linha + detalhe | Tentar de novo, ver log |
| Fila concluída | Notificação do sistema, sem popup modal | Abrir pasta |

## 3. Arquitetura

```text
Views (wx) ──ações──► QueueController ──► DownloadService (threads)
    ▲                       │                     │
    └── modelo da fila ◄────┴── eventos tipados ◄─┘
                              (wx.CallAfter só aqui)
```

1. **Backend sem `wx`:** hoje o `DownloadManager` recebe a `MainFrame` e altera `parent.update_thread` de outra thread (`downloadmanager.py:513`). Ele deve apenas emitir eventos.
2. **Estados em `Enum`:** `QUEUED, PREPARING, DOWNLOADING, PROCESSING, PAUSED, COMPLETED, FAILED, CANCELLED`. O texto traduzido fica só na interface, e o item guarda `error_message`.
3. **Progresso numérico:** guardar `float` e bytes, e formatar na tela. Atualizar a interface em lotes, de 4 a 10 vezes por segundo.
4. **Um adaptador por backend:** `--progress-template` no yt-dlp, parser de texto atual no youtube-dl.
5. **Cancelar um item:** o `Worker` já tem `stop_download()`; falta expor por item. Pausar um download ativo seria parar e retomar do arquivo parcial, e pode ficar para depois.
6. **Preferências:** mesclar o arquivo salvo com os padrões, validar chave a chave e incluir `schema_version`.
7. **Lock:** `synchronized` (`downloadmanager.py:46`) não libera o lock se houver exceção. Basta `with lock:`.

## 4. Ordem sugerida

1. **Base:** corrigir os defeitos da tabela "Problemas de base", com testes.
2. **Estados e eventos:** `Enum`, erros por item e backend sem `wx`.
3. **Janela principal:** nova entrada, presets, fila e `InfoBar`.
4. **Preferências:** categorias e migração das opções.
5. **Acabamento:** SVG, DPI, temas, atalhos e traduções.

## 5. Decisões em aberto

1. **"Baixar" deve iniciar na hora?** Recomendação: sim, com "Só adicionar à fila" no menu.
2. **Exigir wxPython 4.2 ou superior?** Recomendação: sim. O custo é abandonar os wheels 4.1.x citados no README.
3. **Fila em tabela ou em cartões?** Recomendação: tabela com `DataViewCtrl`, mais próxima do nativo e melhor com filas longas. Cartões são mais visuais, mas exigem mais código próprio.
