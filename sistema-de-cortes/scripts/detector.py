#!/usr/bin/env python3
"""Detector de momentos: cruza movimento da imagem, picos de som e cutscene.

Uso: python3 detector.py lote.mp4 [--top 15] [--saida pasta]
Gera:
  pasta/picos.json        lista de momentos candidatos (segundo, nota, motivos)
  pasta/pico_XX_MMSS.jpg  tira densa (3 quadros/s) de cada candidato para eu olhar
"""
import argparse, json, os, subprocess
import numpy as np

FPS = 8          # quadros por segundo analisados
W, H = 160, 90   # resolucao reduzida para medir movimento


def ler_video(path):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps={FPS},scale={W}:{H},format=gray",
           "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(np.float32)


def ler_audio(path, sr=8000):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    x = np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.int16).astype(np.float32) / 32768
    win = sr // FPS
    n = len(x) // win
    rms = np.sqrt((x[:n * win].reshape(n, win) ** 2).mean(1) + 1e-9)
    return 20 * np.log10(rms)


def suavizar(v, k):
    return np.convolve(v, np.ones(k) / k, mode="same")


def zscore_local(v, janela):
    """quanto o valor se destaca do entorno (ultimos ~30 s)"""
    base = suavizar(v, janela)
    desv = np.sqrt(suavizar((v - base) ** 2, janela)) + 1e-6
    return (v - base) / desv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--saida", default="picos")
    ap.add_argument("--trans", default=None, help="t.json da transcricao, para bonus de reacao")
    a = ap.parse_args()
    os.makedirs(a.saida, exist_ok=True)

    fr = ler_video(a.video)
    n = len(fr)
    # 1) movimento: diferenca media entre quadros vizinhos
    mov = np.zeros(n)
    mov[1:] = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))
    # 2) cutscene: faixas pretas em cima e embaixo (letterbox)
    topo = fr[:, :int(H * 0.09), :].mean(axis=(1, 2))
    baixo = fr[:, -int(H * 0.09):, :].mean(axis=(1, 2))
    meio = fr[:, int(H * 0.3):int(H * 0.7), :].mean(axis=(1, 2))
    cutscene = (topo < 6) & (baixo < 6) & (meio > 20)
    cutscene = suavizar(cutscene.astype(float), FPS * 3) > 0.5
    # tela preta / troca de cena brusca (nao conta como acao)
    preto = meio < 8
    # telas de carregamento/transicao: imagem lisa, sem textura (degrade azul, branco, menu)
    textura = fr.std(axis=(1, 2))
    detalhe = np.abs(np.diff(fr, axis=2)).mean(axis=(1, 2))
    liso = suavizar(((detalhe < 2.5) | (textura < 10)).astype(float), FPS) > 0.3
    preto = preto | liso
    # 3) som: volume e subida repentina
    vol = ler_audio(a.video)
    m = min(n, len(vol)); mov, vol, cutscene, preto = mov[:m], vol[:m], cutscene[:m], preto[:m]
    # o tranco de entrar/sair de uma tela lisa nao e acao
    from scipy.ndimage import maximum_filter1d as _mx
    preto = _mx(preto.astype(float), size=FPS // 2) > 0
    subida = np.zeros(m); subida[2:] = vol[2:] - np.minimum(vol[1:-1], vol[:-2])

    def rz(v):  # nota robusta: quantos "desvios" acima do normal do lote
        med = np.median(v); mad = np.median(np.abs(v - med)) * 1.4826 + 1e-6
        return (v - med) / mad
    from scipy.ndimage import median_filter, maximum_filter1d
    # tranco: movimento que salta acima do entorno de 1,5 s (batida, queda, explosao)
    tranco = mov - median_filter(mov, size=int(FPS * 1.5))
    # ataque de som: quanto o volume sobe em relacao ao maximo do ultimo 1 s
    prev = np.concatenate([[vol[0]] * FPS, vol])[:m]
    prev = maximum_filter1d(prev, size=FPS, origin=(FPS - 1) // 2)
    ataque = vol - prev
    z_mov = rz(tranco); z_vol = rz(vol); z_sub = rz(ataque)
    # corte de camera/menu: um unico quadro muda tudo e os vizinhos ficam calmos (na batida, a tela treme varios quadros)
    viz = np.maximum(np.roll(mov, 1), np.roll(mov, -1))
    corte_cena = (mov > 2.2 * viz) & (mov > np.percentile(mov, 90))
    corte_cena = maximum_filter1d(corte_cena * 1.0, size=FPS) > 0
    tranco[corte_cena] = 0; z_mov = rz(tranco)
    nota = np.clip(z_mov, 0, 8) * 1.0 + np.clip(z_sub, 0, 8) * 1.3 + np.clip(z_vol, 0, 5) * 0.5
    junto = maximum_filter1d(((z_mov > 3) * 1.0), size=FPS) * maximum_filter1d(((z_sub > 3) | (z_vol > 3)) * 1.0, size=FPS) > 0
    nota = nota + junto * 4
    # reacao falada logo depois (se houver transcricao): bonus
    reacao = np.zeros(m)
    if a.trans and os.path.exists(a.trans):
        for w in json.load(open(a.trans)):
            i0 = int(w["i"] * FPS)
            if 0 <= i0 < m: reacao[max(0, i0 - FPS * 4):i0] += 1
        nota = nota + np.clip(reacao, 0, 8) * 0.4
    nota[cutscene] *= 0.25
    nota[preto] = 0
    nota[corte_cena & ~junto] *= 0.4
    nota[:FPS * 2] = 0; nota[-FPS * 2:] = 0
    nota = suavizar(nota, FPS // 2)

    # escolher picos separados por pelo menos 20 s
    ordem = np.argsort(-nota)
    escolhidos = []
    for i in ordem:
        if nota[i] <= 0 or len(escolhidos) >= a.top:
            break
        if all(abs(i - j) > FPS * 20 for j in escolhidos):
            escolhidos.append(i)
    escolhidos.sort()

    saida = []
    for k, i in enumerate(escolhidos):
        t = i / FPS
        motivos = []
        if z_mov[i] > 3: motivos.append("tranco na imagem")
        if z_vol[i] > 3: motivos.append("som alto")
        if z_sub[i] > 3: motivos.append("som repentino")
        if reacao[i] >= 3: motivos.append("fala logo depois")
        if junto[i]: motivos.append("imagem+som juntos")
        if cutscene[i]: motivos.append("cutscene")
        mm, ss = divmod(int(t), 60)
        nome = f"{a.saida}/pico_{k:02d}_{mm:02d}{ss:02d}.jpg"
        ini = max(0, t - 4)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{ini:.2f}", "-t", "8", "-i", a.video, "-vf",
                        "fps=3,scale=240:-2,drawtext=text='%{pts\\:hms}':x=4:y=4:fontsize=14:fontcolor=yellow:box=1:boxcolor=black,tile=8x3",
                        "-frames:v", "1", nome])
        saida.append({"t": round(t, 2), "mmss": f"{mm:02d}:{ss:02d}", "nota": round(float(nota[i]), 2),
                      "motivos": motivos, "imagem": nome})
    pct_cut = round(float(cutscene.mean()) * 100)
    json.dump({"cutscene_pct": pct_cut, "picos": saida}, open(f"{a.saida}/picos.json", "w"), ensure_ascii=False, indent=1)
    print(f"cutscene: {pct_cut}% do lote")
    for s in saida:
        print(s["mmss"], s["nota"], ", ".join(s["motivos"]))


if __name__ == "__main__":
    main()
