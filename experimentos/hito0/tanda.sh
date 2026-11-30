export PYTHONUTF8=1
for m in ${M:-"hf.co/Qwen/Qwen3-VL-4B-Instruct-GGUF:Q4_K_M" "hf.co/mradermacher/GUI-Owl-1.5-8B-Instruct-GGUF:Q4_K_S"}; do k=$(echo $m | grep -oE "4B|8B"); for w in calc apps; do timeout 1500 .venv314/Scripts/python -W ignore experimentos/hito0/noche.py $w "$m" > experimentos/hito0/r_${w}_$k.txt 2>&1; done; done; tail -qn1 experimentos/hito0/r_*.txt
