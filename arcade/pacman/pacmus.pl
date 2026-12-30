#!/usr/bin/perl

# Extracts the two songs of Pac-Man (arcade) to MIDI files in mid/ and prints a disassembly.
# tools/pacman_driver_check.py compares them with the game.
#
# Usage: perl pacmus.pl [ROM], the ROM at 6J (default pacman.6j)
#
# cab 2016-12-01
#

use strict;
use MIDI;
use JSON::PP;

# 6J ROM = 0x3000-0x3FFF
my $romfile = $ARGV[0] || "pacman.6j";
open ROM, "<", $romfile
  or die "$romfile: open failed: $!\n";
binmode ROM;
read ROM, my $rom, 4096;
close ROM;

sub readrom { substr $rom, $_[0] - 0x3000, ($_[1] || 1); };

my $frame = 16_500;  # microseconds. The driver runs once per vblank, 60.606 Hz; durations are in frames

my %musicop = (0xf0 => "Goto",
               0xf1 => "Wave select",
               0xf2 => "Octave",
               0xf3 => "Volume",
               0xf4 => "Type",
               0xff => "Halt");

my @songs = ({title => "Game Start", quarter => 32},
             {title => "Intermission", quarter => 20});

# wave 0 is nearly a sine, 1 has the harmonics 1, 2 and 4, 2 is the bass
my @patchmap = (79, 16, 38);

# The pitch table is tuned half a semitone above A = 440 Hz
my $bend = 2048;

my $numsongs = @songs;
my @songptrs = unpack "v*", &readrom(0x3bc8, $numsongs * 3 * 2);
&printarray("songptrs", "%04x", @songptrs);
my @durtbl = unpack "C8", &readrom(0x3bb0, 8);
&printarray("durtbl", "%02x", @durtbl);
my @pitchtbl = unpack "C16", &readrom(0x3bb8, 16);
&printarray("pitchtbl", "%02x", @pitchtbl);

mkdir "mid";
mkdir "xml";
foreach my $i (0 .. $#songs) {
  my ($title, $quarter) = @{$songs[$i]}{qw(title quarter)};
  my $opus = new MIDI::Opus ({'format' => 1, 'ticks' => $quarter});
  my $ctrack = new MIDI::Track;
  $ctrack->events_r([['track_name', 0, $title], ['set_tempo', 0, $frame * $quarter]]);
  my @loop;      # first and last tick + 1
  my @scores;    # voices for tools/nspc_scores.py, with the full lengths of the notes
  push @{$opus->tracks_r}, $ctrack;

  my @vstart = map {$songptrs[$i + $_ * $numsongs]} 0..2;
  printf "Song %02X - %s:\n", $i, $title;
  print "\n  Voice start addresses:\n   ";
  printf " %d:%04X", $_ + 1, $vstart[$_] foreach 0..2;
  print "\n";

  foreach my $v (0..2) {
    next if ord(&readrom($vstart[$v])) == 0;

    my ($time, $wave, $octave, $volume, $type) = (0, 0, 0, 0, 0);
    my $last;      # note that a tie continues
    my $looped = 0;
    my @full;
    my %times;     # when each command is read first
    my $e = [['track_name', 0, "Voice " . ($v+1)],
             ['pitch_wheel_change', 0, $v, $bend]];

    print "    Voice ", $v+1, " data:\n";

    for (my $p = $vstart[$v]; ; $p++) {
      my $cmd = ord(&readrom($p));
      $times{$p} //= $time;
      my $show = sub { printf "      %04X: %-12s%s\n", $p, join(" ", map {sprintf "%02X", ord} split //, &readrom($p, $_[0])), $_[1]
                         unless $looped };

      if ($cmd < 0xf0) {
        my ($note, $dur) = ($cmd & 0x1F, $durtbl[$cmd >> 5]);
        if ($note == 0) {
          &$show(1, sprintf "Tie         Dur %02X", $dur);
        } elsif ($note == 0x10) {
          # pitch 0
          &$show(1, sprintf "Rest        Dur %02X", $dur);
          undef $last;
        } else {
          &$show(1, sprintf "Note %2d (%02x) Dur %02X%s", $note & 0xf, $pitchtbl[$note & 0xf], $dur, $note & 0x10 ? " +8va" : "");
        }

        if ($note == 0 && $last && !$type) {
          $last->[2] += $dur;
          $full[-1]{$_} += $dur foreach qw(played full);
        } elsif ($note == 0 ? $last : $note != 0x10) {
          # Every note, also a tie, sets the volume again.  Types 1 to 4 lower it by 1 every 1, 2, 4 or 8 frames
          # until it is 0, the first time at once.  A tie then strikes the note again.
          my $len = $dur;
          if ($type) {
            my $sounds = ($volume - 1) << ($type - 1);
            $len = $sounds if $sounds < $len;
          }
          # The first voice has 4 extra frequency bits
          my $mnote = $note ? 46 + ($note & 0xf) + 12 * ($octave + ($note >> 4)) - ($v == 0 ? 48 : 0) : $last->[4];
          $last = ['note', $time, $len, $v, $mnote, $volume << 3];
          push @$e, $last;
          push @full, {start => $time, played => $len, full => $dur, pitch => $mnote, velocity => $volume << 3,
                       levels => [$volume << 3, $volume << 3], program => $patchmap[$wave], instrument => "$wave"};
        }
        $time += $dur;
        next;
      }

      my ($op1, $op2) = unpack "C2", &readrom($p+1, 2);
      &$show($cmd == 0xf0 ? 3 : $cmd < 0xf5 ? 2 : 1, $musicop{$cmd});
      if ($cmd == 0xf0) {
        # goto, back to the first note.  Play the loop twice
        last if $looped++;
        $p = ($op2 << 8) + $op1 - 1;
        @loop = ($times{$p + 1}, $time);
        next;
      }
      last if $cmd == 0xff;
      $p++;
      if ($cmd == 0xf1) {
        $wave = $op1;
        push @$e, ['patch_change', $time, $v, $patchmap[$wave]];
      } elsif ($cmd == 0xf2) {
        $octave = $op1;
      } elsif ($cmd == 0xf3) {
        $volume = $op1;
      } elsif ($cmd == 0xf4) {
        $type = $op1;
      }
    }
    my $track = new MIDI::Track;
    $track->events_r(MIDI::Score::score_r_to_events_r($e));
    push @{$opus->tracks_r}, $track;
    push @scores, {voice => $v, notes => \@full};
    print "\n";
  }
  $opus->write_to_file(sprintf "mid/%02X - %s.mid", $i, $title);

  my $file = sprintf "xml/%02X - %s.json", $i, $title;
  open my $out, ">", $file or die "$file: $!";
  print $out JSON::PP->new->canonical->encode({title => $title, ticks => $quarter, loop => @loop ? \@loop : undef, voices => \@scores,
                                               tempos => [[0, 60_000_000 / $frame / $quarter]]});
  close $out;
}

sub printarray {
  my ($label, $fmt, @v) = @_;
  print "$label: ", join(",", map {sprintf $fmt, $_} @v), "\n";
}
