# Sonic Pi fx: one riff through nested effects (echo inside a wobble, with a slicer pass), and a final reverb.
# 120 BPM. @render seconds=8
use_bpm 120
live_loop :fx do
  use_synth :saw
  with_fx :reverb, room: 0.7, mix: 0.3 do
    with_fx :wobble, phase: 1, cutoff_min: 70, cutoff_max: 110 do
      with_fx :echo, phase: 0.375, decay: 2 do
        notes = ring(:a2, :c3, :e3, :g3)
        4.times do
          play notes.tick, release: 0.4, cutoff: 90, amp: 0.7
          sleep 0.5
        end
      end
    end
  end
end
live_loop :tick do
  with_fx :slicer, phase: 0.25 do
    sample :loop_amen, amp: 0.6, rate: 0.8
    sleep 4
  end
end
