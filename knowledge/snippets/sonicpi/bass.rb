# Sonic Pi bass: a tb303 riff over A minor with a changing cutoff, doubled by a sub sine an octave down.
# 100 BPM. @render seconds=8
use_bpm 100
use_random_seed 5
riff = ring(33, 33, 36, 33, 40, 33, 31, 33)       # A1 A1 C2 A1 E2 A1 G1 A1 as MIDI numbers
live_loop :riff do
  use_synth :tb303
  play riff.tick, release: 0.22, cutoff: rrand(70, 100), res: 0.8, amp: 0.9
  sleep 0.5
end
live_loop :sub do
  use_synth :beep
  play riff.tick - 12, release: 0.3, amp: 0.4
  sleep 0.5
end
