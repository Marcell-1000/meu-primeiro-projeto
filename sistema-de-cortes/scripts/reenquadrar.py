#!/usr/bin/env python3
"""Reenquadra um video horizontal (16:9) para vertical 9:16 em tela cheia,
seguindo automaticamente onde esta a acao, e preserva as legendas do jogo.

uso: python3 reenquadrar.py entrada.mp4 saida.mp4 [--ass overlay.ass] [--sem-legenda-jogo]
"""
import argparse, subprocess, json
import numpy as np, cv2


def info(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=width,height,r_frame_rate:format=duration",
                                   "-of", "json", path])
    j = json.loads(out)
    s = j["streams"][0]
    n, d = s["r_frame_rate"].split("/")
    return s["width"], s["height"], float(n) / float(d), float(j["format"]["duration"])


def frames(path, w, h, vf=None):
    cmd = ["ffmpeg", "-v", "error", "-i", path]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=10**8)
    tam = w * h * 3
    while True:
        b = p.stdout.read(tam)
        if len(b) < tam:
            break
        yield np.frombuffer(b, np.uint8).reshape(h, w, 3)
    p.wait()


def trajetoria(path, W, H, fps, cw):
    """Calcula o centro X da janela de corte para cada frame."""
    aw, ah = 480, int(480 * H / W) // 2 * 2
    sal = cv2.saliency.StaticSaliencySpectralResidual_create()
    xs = np.arange(aw)
    centro = np.exp(-((xs - aw / 2) ** 2) / (2 * (aw * 0.22) ** 2))  # personagem costuma ficar no meio
    ant = None
    alvo = []
    for f in frames(path, aw, ah, f"scale={aw}:{ah}"):
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        corpo = g[int(ah * 0.08):int(ah * 0.78)]  # ignora HUD do topo e legendas de baixo
        ok, s = sal.computeSaliency(corpo)
        col = s.mean(0) if ok else np.zeros(aw)
        if ant is not None:
            mov = cv2.absdiff(corpo, ant).astype(np.float32)
            mov -= np.median(mov)  # tira o movimento geral de camera
            col = col / (col.max() + 1e-6) + 1.5 * np.clip(mov, 0, None).mean(0) / (np.clip(mov, 0, None).mean(0).max() + 1e-6)
        ant = corpo
        peso = (col / (col.max() + 1e-6)) ** 2 * (0.35 + centro)
        alvo.append(float((peso * xs).sum() / (peso.sum() + 1e-6)) * W / aw)
    alvo = np.array(alvo) if alvo else np.array([W / 2])
    # suaviza: media movel longa + zona morta + velocidade maxima (camera calma)
    k = max(1, int(fps * 1.2))
    pad = np.pad(alvo, (k, k), mode="edge")
    suave = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), mode="same")[k:-k]
    x = np.empty_like(suave)
    x[0] = suave[0]
    vmax = W * 0.25 / fps  # no maximo 1/4 da tela por segundo
    for i in range(1, len(suave)):
        d = suave[i] - x[i - 1]
        if abs(d) < cw * 0.08:
            d = 0
        x[i] = x[i - 1] + np.clip(d, -vmax, vmax)
    return np.clip(x, cw / 2, W - cw / 2)


def legenda_jogo(f, W, H):
    """Extrai o texto branco da legenda do jogo (parte de baixo, centro)."""
    x0, x1 = int(W * 0.25), int(W * 0.75)
    y0, y1 = int(H * 0.76), int(H * 0.935)
    reg = f[y0:y1, x0:x1]
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    texto = ((hsv[..., 2] > 225) & (hsv[..., 1] < 35)).astype(np.uint8) * 255
    # remove manchas grandes (brilho do cenario) mantendo letras finas
    n, lab, st, _ = cv2.connectedComponentsWithStats(texto, 8)
    lim_h = (y1 - y0) * 0.22
    ok = np.zeros(n, bool)
    for i in range(1, n):
        w_, h_, a = st[i, 2], st[i, 3], st[i, 4]
        ok[i] = h_ < lim_h and w_ < h_ * 4 + 10 and a > 4
    texto = ok[lab].astype(np.uint8) * 255
    if texto.sum() < 255 * 150:  # pouco texto -> sem legenda nesse frame
        return None
    return texto


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("entrada")
    ap.add_argument("saida")
    ap.add_argument("--ass")
    ap.add_argument("--sem-legenda-jogo", action="store_true")
    ap.add_argument("--com-legenda-jogo", action="store_true", help="forca a copia ampliada da legenda do jogo (padrao so na tela cheia)")
    ap.add_argument("--fade", type=float, default=0)
    ap.add_argument("--aspecto", type=float, default=9/16, help="largura/altura do recorte (9/16 = tela cheia; 3/4 = menos zoom)")
    ap.add_argument("--y0", type=int, default=-1, help="altura onde o video comeca no formato com faixas")
    ap.add_argument("--fixo", action="append", default=[], help="ini:fim:centro_x(0-1) forca o enquadramento")
    a = ap.parse_args()

    W, H, fps, dur = info(a.entrada)
    cw = int(H * a.aspecto) // 2 * 2
    xs = trajetoria(a.entrada, W, H, fps, cw)
    for f in a.fixo:
        i0, i1, c = [float(v) for v in f.split(":")]
        alvo = min(max(c * W, cw / 2), W - cw / 2)
        a0, a1 = int(i0 * fps), min(len(xs), int(i1 * fps))
        rampa = int(fps * 0.4)
        for k in range(max(0, a0 - rampa), a1):
            peso = 1.0 if k >= a0 else (k - (a0 - rampa)) / rampa
            xs[k] = xs[k] * (1 - peso) + alvo * peso
    OW, OH = 1080, 1920
    vf = [f"ass={a.ass}"] if a.ass else []
    af = "loudnorm=I=-14:TP=-1.5"
    if a.fade:
        af = f"afade=t=out:st={max(0, dur - a.fade):.2f}:d={a.fade}," + af
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", f"{OW}x{OH}", "-r", f"{fps}", "-i", "-", "-i", a.entrada,
                            "-map", "0:v", "-map", "1:a",
                            "-vf", ",".join(["hqdn3d=1.5:1.5:3:3", "unsharp=5:5:0.8:3:3:0.3"] + vf + ["format=yuv420p"]) ,
                            "-af", af, "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-tune", "film",
                            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest",
                            "-movflags", "+faststart", a.saida], stdin=subprocess.PIPE)
    ultimo = None
    for i, f in enumerate(frames(a.entrada, W, H)):
        cx = xs[min(i, len(xs) - 1)]
        x0 = int(round(cx - cw / 2))
        rec = f[:, x0:x0 + cw]
        if abs(a.aspecto - 9 / 16) < 1e-6:
            out = cv2.resize(rec, (OW, OH), interpolation=cv2.INTER_LANCZOS4)
        else:
            fh = int(OW * H / cw) // 2 * 2
            fg = cv2.resize(rec, (OW, fh), interpolation=cv2.INTER_LANCZOS4)
            bw = int(H * OW / OH) // 2 * 2
            bx = min(max(int(cx - bw / 2), 0), W - bw)
            pequeno = cv2.resize(f[:, bx:bx + bw], (OW // 8, OH // 8), interpolation=cv2.INTER_AREA)
            out = cv2.resize(cv2.GaussianBlur(pequeno, (0, 0), 3), (OW, OH), interpolation=cv2.INTER_LINEAR)
            out = (out * 0.55).astype(np.uint8)
            y0 = a.y0 if a.y0 >= 0 else (OH - fh) // 2 + 60
            out[y0:y0 + fh] = fg
        if not a.sem_legenda_jogo and (a.com_legenda_jogo or abs(a.aspecto - 9 / 16) < 1e-6):
            t = legenda_jogo(f, W, H)
            if t is not None:
                ultimo = (t, 6)
            elif ultimo and ultimo[1] > 0:
                t, ultimo = ultimo[0], (ultimo[0], ultimo[1] - 1)
            if t is not None:
                esc = OW * 0.94 / t.shape[1]
                t = cv2.resize(t, None, fx=esc, fy=esc, interpolation=cv2.INTER_LINEAR)
                borda = cv2.dilate(t, np.ones((7, 7), np.uint8))
                th, tw = t.shape
                yb = int(OH * 0.70)
                xb = (OW - tw) // 2
                reg = out[yb:yb + th, xb:xb + tw].astype(np.float32)
                ab = (borda / 255.0)[..., None]
                at = (t / 255.0)[..., None]
                reg = reg * (1 - ab * 0.85)
                reg = reg * (1 - at) + 255 * at
                out[yb:yb + th, xb:xb + tw] = reg.astype(np.uint8)
        enc.stdin.write(out.tobytes())
    enc.stdin.close()
    enc.wait()


if __name__ == "__main__":
    main()
