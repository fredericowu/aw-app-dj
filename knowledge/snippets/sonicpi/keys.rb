# Sonic Pi keys: piano chords (Am7, Fmaj7, C, G7) with a plucked arpeggio on top.
# 96 BPM, one bar = 2.5 s. @render seconds=8
use_bpm 96
chords = ring(chord(:a3, :minor7), chord(:f3, :major7), chord(:c4, :major), chord(:g3, :dom7))
live_loop :chords do
  use_synth :piano
  play chords.tick, release: 2.5, amp: 1.2
  sleep 4
end
live_loop :arp do
  use_synth :pluck
  c = chords[tick(:step) / 4]          # one iteration = 1 beat, so a chord lasts 4 beats
  play c[0] + 12, release: 0.5, amp: 0.8
  sleep 0.5
  play c[2] + 12, release: 0.5, amp: 0.7
  sleep 0.5
end
