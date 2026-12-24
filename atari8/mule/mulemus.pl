#!/usr/bin/perl
#
# MULEMUS - convert the title theme of Atari 8-bit M.U.L.E. (1983, Electronic Arts) to MIDI
#
# usage: mulemus.pl [options] <disk.atr>
#   -o file   output file (default "M.U.L.E. - Title Theme.mid")
#   -s        end each note when the driver's envelope reaches silence, instead of at its
#             written length
#   -l n      play the tune n times (default 1)
#   -x        list the notes as text on stdout as well
#
# The title program is in the disk's boot sectors: $81 sectors of 128 bytes loaded at $7BEF.
# The game later overwrites it, so a dump of the running game does not have the music.
#
# The driver (init $7C80, play $7CC6, called by the vertical blank handler at $84F3 while $83E9
# is not 0; $7C5B-$7C6A are its settings):
#   voice   sequence       pointer  AUDF from      AUDC  hold  decay
#     1     $7FA8-$80BA    $F0      table $7C0C    $C8    2     1
#     2     $80BC-$823F    $F2      table $7C2A    $A6    12    2
#     3     $8241-$83B7    $F4      table $7C2A    $A6    12    2
#     4     $83B9-$83C8    $F6      the byte       $08    2     0
#
# Sequence byte, voices 1-3:  bits 0-5 note, bit 6 silent (a rest), bit 7 a length byte follows.
# The length is in frames and stays in force until the next one. Voice 4 has one AUDF value per
# byte, $7C6A (12) frames each.
#
# Voices 2-4 start over when they reach their end. When voice 1 does, the driver goes silent for
# one frame and starts all four over.
#
# Envelope: the volume is held for "hold" frames, then drops by 1 every decay+1 frames, or
# straight to 0 when decay is 0.
#
# Pitch (AUDCTL = 0, so the voices count at 1789772.5/28 Hz):
#   $A6 is a pure tone, clock / (2*(AUDF+1)): note n is MIDI n+48.
#   $C8 is the 4-bit noise pattern, which repeats every 15 steps, or 15/gcd(15, AUDF+1): the tone
#   is clock / ((AUDF+1) * that). The table looks as if it jumps between notes 11 and 12, but
#   AUDF+1 is a multiple of 3 from there on, and note n is MIDI n+24 all the way.
#   Tuning is within half a semitone; the worst is note 38 of voices 2 and 3, 0.50 flat.
#
# Voice 4 is noise. Which drum each of its three values stands for is a guess, see %DRUM.
#
# Timing: one frame is 1/59.92 s (NTSC). A quarter note is 24 frames, about 150 per minute.
#
# The output has been checked against the POKEY writes of the driver's own code, run by
# tools/recon/atari8/mule_music_check.py in ghidra-retro-machines (bead grm-1.11.36, 2026-12-23).
# The driver entry points were found by the owner of both projects.

use strict;
use warnings;
use Getopt::Std;
use MIDI;

my $BASE = 0x7BEF;
my $FRAME = 262 * 114 / 1789772.5;           # seconds
my $PPQ = 48;
my $TICKS = 2;                               # MIDI ticks per frame
my %DRUM = (0x80 => 42, 0x40 => 36, 0x08 => 38);   # bass drum, snare, closed hi-hat
my @NAME = ('Voice 1 (bass)', 'Voice 2', 'Voice 3', 'Voice 4 (noise)');
my @PATCH = (33, 80, 80);                    # finger bass, square lead (counted from 0)
my @SEQ = ([0x7FA8, 0x80BB], [0x80BC, 0x8240], [0x8241, 0x83B8], [0x83B9, 0x83C9]);
my @INIT = ("\xA9\xA8\x85\xF0\xA9\x7F\x85\xF1", "\xA9\xBC\x85\xF2\xA9\x80\x85\xF3",
            "\xA9\x41\x85\xF4\xA9\x82\x85\xF5", "\xA9\xB9\x85\xF6\xA9\x83\x85\xF7");

my %opt = (o => 'M.U.L.E. - Title Theme.mid', l => 1);
getopts('o:sl:x', \%opt) && @ARGV == 1 && $opt{l} =~ /^[1-9]\d*$/
  or die "usage: $0 [-s] [-x] [-l times] [-o file.mid] <disk.atr>\n";

my $atr = slurp($ARGV[0]);
length $atr > 16 && unpack('v', $atr) == 0x0296 or die "$ARGV[0]: not an .atr disk image\n";
my $boot = substr($atr, 16);                 # the first three sectors are 128 bytes in any .atr
unpack('v', substr($boot, 2, 2)) == $BASE && unpack('v', substr($atr, 4, 2)) == 128
  or die "$ARGV[0]: not the M.U.L.E. disk (boot sectors do not load at \$7BEF)\n";
my $mem = "\0" x 0x10000;
my $len = 128 * ord substr($boot, 1, 1);
substr($mem, $BASE, $len) = substr($boot, 0, $len);
for my $v (0 .. 3) {
  index(substr($mem, 0x7C80, 0x46), $INIT[$v]) >= 0
    or die "$ARGV[0]: the music driver at \$7C80 is not the known one\n";
}

my @seq = map { read_voice($_) } 0 .. 3;     # each [frames, AUDF, silent, note]
my $total = 0;
$total += $_->[0] for @{$seq[0]};
printf STDERR "%d frames, %.1f s, %.1f quarter notes per minute\n",
  $total, $total * $FRAME, 60 / (24 * $FRAME);

my $opus = MIDI::Opus->new({format => 1, ticks => $PPQ});
my @tempo = (['set_tempo', 0, int($PPQ / $TICKS * $FRAME * 1e6 + 0.5)],
             ['time_signature', 0, 4, 2, 24, 8], ['track_name', 0, 'M.U.L.E. - Title Theme']);
add_track(@tempo);
for my $v (0 .. 3) {
  my $ch = $v == 3 ? 9 : $v;
  my @ev = (['track_name', 0, $NAME[$v]]);
  push @ev, ['patch_change', 0, $ch, $PATCH[$v]] if $v < 3;
  my $n = 0;
  for my $pass (0 .. $opt{l} - 1) {
    my $start = $pass * ($total + 1);        # the silent frame between two passes
    my ($t, $i) = (0, 0);
    while ($t < $total) {
      my ($frames, $audf, $silent, $note) = @{$seq[$v][$i++ % @{$seq[$v]}]};
      my $dur = $frames;
      $dur = $total - $t if $dur > $total - $t;
      if (!$silent) {
        my $audible = audible($v);
        my $d = $opt{s} && $audible < $dur ? $audible : $dur;
        my $key = $v == 3 ? $DRUM{$audf} // die sprintf "unknown noise value \$%02X\n", $audf
                : $note + ($v ? 48 : 24);
        push @ev, ['note', ($start + $t) * $TICKS, $d * $TICKS, $ch, $key, volume($v) * 14];
        printf "%d %d %d %d %02X\n", $v + 1, $start + $t, $d, $key, $audf if $opt{x};
        $n++;
      }
      $t += $frames;
    }
  }
  add_track(@ev);
  printf STDERR "  %-16s %4d notes\n", $NAME[$v], $n;
}
$opus->write_to_file($opt{o});

sub slurp {
  my ($f) = @_;
  open my $fh, '<:raw', $f or die "$f: $!\n";
  local $/;
  return <$fh>;
}

sub rb { return ord substr($mem, $_[0], 1) }

sub add_track {
  push @{$opus->tracks_r},
    MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r([@_])});
}

sub read_voice {
  my ($v) = @_;
  my ($p, $end) = @{$SEQ[$v]};
  my @out;
  my $frames = rb(0x7C67 + $v);
  while ($p < $end) {
    my $b = rb($p++);
    if ($v == 3) { push @out, [$frames, $b, 0]; next }
    $frames = rb($p++) if $b & 0x80;
    push @out, [$frames, rb(($v ? 0x7C2A : 0x7C0C) + ($b & 0x3F)), $b & 0x40, $b & 0x3F];
  }
  return \@out;
}

sub volume { return rb(0x7C5B + $_[0]) & 15 }

# Frames until the envelope is silent.
sub audible {
  my ($v) = @_;
  my ($hold, $decay) = (rb(0x7C5F + $v), rb(0x7C63 + $v));
  return $hold unless $decay;
  return $hold + volume($v) * ($decay + 1) - 1;
}
