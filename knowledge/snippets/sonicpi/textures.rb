# Sonic Pi texture: a slow dark_ambience pad, a hollow chord and vinyl hiss, all under a big reverb.
# 70 BPM. @render seconds=8
use_bpm 70
live_loop :hiss do
  sample :vinyl_hiss, amp: 0.5
  sleep sample_duration(:vinyl_hiss)
end
live_loop :pad do
  use_synth :hollow
  with_fx :reverb, room: 0.95, mix: 0.6 do
    play chord(:e3, :minor7), attack: 1, release: 3, amp: 0.8
    sleep 4
  end
end
live_loop :air do
  use_synth :dark_ambience
  play :a2, attack: 0.5, release: 3.5, amp: 0.6
  sleep 4
end
