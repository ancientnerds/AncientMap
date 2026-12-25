cd /c/PythonProjects/AncientMap; X=output/remediation/final-2026-12-21; export L=2026-12-24m; . $X/drivers/fields/env.sh
echo "SLOT=$SLOT"
$SLOT --stamp '%\_fields-wd5s-%' -- bash scripts/remediation/wd5_wave.sh $L $P wd5s; echo "WAVE_EXIT=$?"
