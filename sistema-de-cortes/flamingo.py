#!/usr/bin/env python3
"""Gera a camada animada do flamingo reagindo (video com transparencia).

uso: python3 flamingo.py saida.mov duracao "tranquilo:0,chocado:3.9,rindo:14.8,..." [--tam 340]
Cada reacao vale do seu inicio ate o inicio da proxima, com transicao suave.
"""
import argparse, math, subprocess
from PIL import Image

PASTA = "/home/claude/qg/reacoes"
FPS = 30
TRANS = 0.35


def movimento(nome, t, dt):
    """(dx, dy, angulo, escala) para a reacao `nome`, t = tempo absoluto, dt = tempo desde que entrou."""
    entrada = math.exp(-dt * 7) if dt >= 0 else 0
    dx = dy = ang = 0.0
    esc = 1.0 + 0.18 * entrada  # "pulinho" de entrada
    if nome == "rindo":
        dy = -abs(math.sin(t * 9)) * 16
        ang = math.sin(t * 9) * 5
    elif nome == "chocado":
        dx = math.sin(dt * 60) * 14 * math.exp(-dt * 4) + math.sin(t * 50) * 1.5
        esc += 0.08 * math.exp(-dt * 3)
    elif nome in ("bravo", "nervoso"):
        k = 6 if nome == "bravo" else 3
        dx = math.sin(t * 55) * k
        dy = math.cos(t * 47) * k * 0.6
    elif nome == "tranquilo":
        ang = math.sin(t * 2.2) * 5
        dy = math.sin(t * 4.4) * 3
    elif nome == "confuso":
        ang = math.sin(t * 1.8) * 9
    elif nome == "comemorando":
        dy = -abs(math.sin(t * 6)) * 24
        ang = math.sin(t * 12) * 4
    elif nome in ("apaixonado", "joinha"):
        esc += math.sin(t * 5) * 0.03
    elif nome in ("detetive", "espiando"):
        dx = math.sin(t * 1.5) * 10
    elif nome == "desmaiado":
        ang = -8 + math.sin(t * 3) * 6
    elif nome == "facepalm":
        dy = math.sin(t * 2) * 3
    return dx, dy, ang, esc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("saida")
    ap.add_argument("duracao", type=float)
    ap.add_argument("roteiro")
    ap.add_argument("--tam", type=int, default=340)
    a = ap.parse_args()
    itens = []
    for parte in a.roteiro.split(","):
        n, ini = parte.split(":")
        itens.append((n.strip(), float(ini)))
    fins = [itens[i + 1][1] for i in range(len(itens) - 1)] + [a.duracao + 1]
    imgs = {n: Image.open(f"{PASTA}/{n}.png").convert("RGBA").resize((a.tam, a.tam), Image.LANCZOS)
            for n, _ in itens}
    C = int(a.tam * 1.6) // 2 * 2
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                            "-s", f"{C}x{C}", "-r", str(FPS), "-i", "-", "-c:v", "qtrle", a.saida],
                           stdin=subprocess.PIPE)
    for k in range(int(a.duracao * FPS)):
        t = k / FPS
        quadro = Image.new("RGBA", (C, C), (0, 0, 0, 0))
        for (n, ini), fim in zip(itens, fins):
            if t < ini - TRANS / 2 or t > fim + TRANS / 2:
                continue
            alfa = 1.0
            if ini > 0:
                alfa = min(alfa, (t - (ini - TRANS / 2)) / TRANS)
            alfa = min(alfa, ((fim + TRANS / 2) - t) / TRANS)
            alfa = max(0.0, min(1.0, alfa))
            dx, dy, ang, esc = movimento(n, t, t - ini if ini > 0 else 99)
            im = imgs[n]
            if esc != 1.0:
                s = int(a.tam * esc)
                im = im.resize((s, s), Image.BILINEAR)
            if ang:
                im = im.rotate(ang, resample=Image.BICUBIC, expand=True)
            if alfa < 1:
                r, g, b, al = im.split()
                al = al.point(lambda v: int(v * alfa))
                im = Image.merge("RGBA", (r, g, b, al))
            x = int((C - im.width) / 2 + dx)
            y = int((C - im.height) / 2 + dy)
            quadro.alpha_composite(im, (max(0, min(C - im.width, x)), max(0, min(C - im.height, y))))
        enc.stdin.write(quadro.tobytes())
    enc.stdin.close()
    enc.wait()


if __name__ == "__main__":
    main()
