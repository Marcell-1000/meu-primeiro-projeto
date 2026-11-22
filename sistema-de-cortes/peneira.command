#!/bin/bash
# =============================================================
#  PENEIRA AUTOMÁTICA DE CORTES (QG de Vice)
#  Roda junto com o gravar_live.command.
#  - A cada bloco novo gravado em Filmes/Lives, mede o volume
#  - Onde tem pico de grito/reação, recorta ~60 s automaticamente
#  - Salva os trechos em Filmes/Lives/Candidatos (arquivos pequenos)
#  PARAR: clique nesta janela e aperte  Control + C
# =============================================================

# grava no HD externo, se estiver conectado; se não, no Mac
if [ -d "/Volumes/QG HD" ]; then
  PASTA="/Volumes/QG HD/QG de Vice/1. Gravações brutas"
else
  PASTA="$HOME/Movies/Lives"
fi
SAIDA="$PASTA/Candidatos"
MAX_POR_BLOCO=5        # no máximo 5 candidatos por bloco de 20 min
ANTES=35               # segundos antes do pico
DURACAO=60             # duração de cada candidato
LIMIAR_DB=9            # quantos dB acima do normal conta como "pico"
DISTANCIA=90           # distância mínima entre dois candidatos (s)

# ---------- encontrar o ffmpeg ----------
FFMPEG=""
for c in "$(command -v ffmpeg)" "$HOME/ffmpeg" "$HOME/Downloads/ffmpeg" "/usr/local/bin/ffmpeg"; do
  if [ -n "$c" ] && [ -x "$c" ]; then FFMPEG="$c"; break; fi
done
if [ -z "$FFMPEG" ]; then
  echo "❌ Não encontrei o 'ffmpeg'. Deixe ele na pasta Downloads."
  read -n 1 -s -r -p "Aperte qualquer tecla para fechar..."; exit 1
fi

mkdir -p "$SAIDA"
echo ""
echo "🔎 PENEIRA LIGADA"
echo "   Olhando:   $PASTA"
echo "   Salvando:  $SAIDA"
echo "   ⏹  Para PARAR: Control + C"
echo ""

processar() {
  local arq="$1"
  local nome; nome="$(basename "$arq" .mp4)"
  local marca="$SAIDA/.feito_$nome"
  [ -f "$marca" ] && return

  echo "⏳ Analisando $nome ..."
  # volume (RMS) segundo a segundo: "segundo dB"
  local tabela
  tabela="$("$FFMPEG" -hide_banner -nostats -v error -i "$arq" -vn -ac 1 -ar 16000 \
    -af "asetnsamples=n=16000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-" \
    -f null - 2>/dev/null | awk '
      /pts_time:/ { split($0, a, "pts_time:"); t = int(a[2]) }
      /RMS_level=/ { split($0, b, "="); if (b[2] != "-inf") print t, b[2] }')"

  if [ -z "$tabela" ]; then
    echo "   (sem áudio, pulando)"; touch "$marca"; return
  fi

  local total; total="$(echo "$tabela" | tail -1 | awk '{print $1}')"
  local mediana; mediana="$(echo "$tabela" | awk '{print $2}' | sort -n | awk '{v[NR]=$1} END {print v[int((NR+1)/2)]}')"

  # escolhe os picos mais altos, respeitando a distância mínima
  local picos
  picos="$(echo "$tabela" | sort -k2 -n -r | awk -v med="$mediana" -v lim="$LIMIAR_DB" \
      -v dist="$DISTANCIA" -v max="$MAX_POR_BLOCO" '
      $2 - med < lim { exit }
      { ok = 1; for (i = 1; i <= n; i++) { d = $1 - p[i]; if (d < 0) d = -d; if (d < dist) ok = 0 }
        if (ok) { p[++n] = $1; print $1 }
        if (n >= max) exit }' | sort -n)"

  if [ -z "$picos" ]; then
    echo "   nenhum pico forte neste bloco."
  fi
  local qtd=0
  for s in $picos; do
    local ini=$(( s - ANTES )); [ $ini -lt 0 ] && ini=0
    local mm=$(( s / 60 )); local ss=$(( s % 60 ))
    local out; out="$(printf "%s/%s_min%02d-%02d.mp4" "$SAIDA" "$nome" $mm $ss)"
    "$FFMPEG" -hide_banner -v error -y -ss "$ini" -i "$arq" -t "$DURACAO" -c copy \
      -avoid_negative_ts make_zero -movflags +faststart "$out" && qtd=$((qtd + 1))
  done
  touch "$marca"
  echo "   ✅ $qtd candidato(s) salvos (bloco de $((total / 60)) min)."
}

while true; do
  for arq in "$PASTA"/live_*.mp4; do
    [ -e "$arq" ] || continue
    # pula o bloco que ainda está sendo gravado (mexido no último minuto)
    if [ -n "$(find "$arq" -mmin -1 2>/dev/null)" ]; then continue; fi
    processar "$arq"
  done
  sleep 30
done
