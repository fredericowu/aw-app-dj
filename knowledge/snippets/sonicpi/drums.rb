# Sonic Pi drums: kick, snare and hats from the CC0 samples, a Euclidean hat pattern with spread.
# 120 BPM, one bar = 2 s. @render seconds=8
use_bpm 120
use_random_seed 3
live_loop :kick do
  sample :bd_haus, amp: 1.2
  sleep 1
end
live_loop :snare do
  sleep 1
  sample :sn_dub, amp: 0.8
  sleep 1
end
live_loop :hats do
  pat = spread(5, 8)
  8.times do |i|
    sample :drum_cymbal_closed, amp: rrand(0.25, 0.45), pan: rrand(-0.3, 0.3) if pat[i]
    sample :elec_tick, amp: 0.3 unless pat[i]
    sleep 0.5
  end
end
live_loop :open do
  sleep 1.5
  sample :drum_cymbal_open, amp: 0.3
  sleep 0.5
end
