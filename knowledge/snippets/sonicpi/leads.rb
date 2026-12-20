# Sonic Pi lead: a prophet melody drawn from A minor pentatonic, random but seeded, with a slow filter sweep.
# 110 BPM. @render seconds=8
use_bpm 110
use_random_seed 21
use_synth :prophet
notes = scale(:a3, :minor_pentatonic, num_octaves: 2)
live_loop :lead do
  with_fx :reverb, room: 0.8, mix: 0.35 do
    8.times do |i|
      play notes.choose, release: 0.4, cutoff: 70 + i * 4, amp: 0.7 unless one_in(5)
      sleep 0.5
    end
  end
end
live_loop :drone do
  use_synth :dsaw
  play :a2, release: 3.5, attack: 0.5, cutoff: 80, amp: 0.4
  sleep 4
end
