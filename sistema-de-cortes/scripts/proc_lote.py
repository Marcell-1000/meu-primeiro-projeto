import sys,json,os
sys.path.insert(0,'/home/claude/cortes')
os.environ.setdefault('WHISPER_MODEL','/home/claude/models/whisper-small')
import sistema_cortes as s
v=sys.argv[1]
json.dump(s.volume_por_segundo(v),open('v.json','w'))
p=s.transcrever(v); json.dump(p,open('t.json','w'),ensure_ascii=False)
print("ok",len(p))
import subprocess
subprocess.run(['python3','/home/claude/cortes/detector.py',v,'--trans','t.json','--top','20','--saida','picos'])
print('picos ok')
