package KondoSound;
#
# Reads songs of the sound driver in Super Mario Bros. 2 and 3 (music by Koji Kondo) and writes txt/ and mid/ files.
# Checked against the driver: docs/nes-driver-check.md
#
# A song is a chain of segments.  A segment has a table of note lengths, and a track for each voice.  It ends with the track
# of square 2, and all voices go on to the next one.  In a track:
#   00       square 2: end.  Square 1: the pitch falls from here on.  Triangle: silence.  Noise and samples: back to the start
#   01-7D    a note, 2 per semitone, or a drum
#   7E       rest (01 for noise)
#   8n-Fn    length n of the table from here on, and for squares the sound in the high digit
#   FF       Mario 3, after a note of a square: no time passes, and the next note slides up from that pitch

use strict;
use MIDI;
use Exporter 'import';
our @EXPORT = ('extract', 'load', 'chain', 'byte', 'word');

my $PPQ = 480;
my $BEND_RANGE = 24;
my @VOICES = ('Square 1', 'Square 2', 'Triangle', 'Noise', 'Samples');
my @NOTES = ('C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B');

our $song;
my ($memory, %game) = ("\0" x 0x10000);

sub byte { return unpack 'C', substr $memory, $_[0], 1; }
sub word { return unpack 'v', substr $memory, $_[0], 2; }

# load(file, address => 8 KB bank, ...)
sub load {
  my ($file, %banks) = @_;
  open my $nes, '<', $file or die "couldn't open $file: $!\n";
  binmode $nes;
  foreach my $address (keys %banks) {
    seek $nes, 0x10 + 0x2000 * $banks{$address}, 0;
    read $nes, substr($memory, $address, 0x2000), 0x2000;
  }
}

# The segments of a song, and the position of the one it goes back to, from the tables of first and last segments and loops
sub chain {
  my ($starts, $ends, $loops, $n) = @_;
  my ($start, $end, $loop) = map { byte($_ + $n) } $starts, $ends, $loops;
  return [[$start .. $end], $loop ? $loop - $start : undef];
}

# extract(lengths => tables of note lengths, size => bytes of a header, sounds => \&function that gives the address of the levels
#         for a sound and length, silence => frames a 00 of the triangle lasts if not its length, percussion => \&function,
#         drums => {byte => GM drum}, samples => {byte => GM drum},
#         songs => {number => [title, address of the offsets of headers, address of the headers, chain, factor for the quarter]})
# percussion says for a song whether its only percussion track is for samples; without it there are two.
sub extract {
  (%game) = @_;
  foreach $song (sort {$a <=> $b} keys %{$game{songs}}) {
    printf STDERR "%02x ", $song;
    my $name = sprintf '%02x-%s', $song, $game{songs}{$song}[0];
    write_text("txt/$name");
    write_midi("mid/$name.mid");
  }
  print STDERR "\n";
}

# Table of lengths, address of the data and start of the track of each voice (undef if there is none)
sub header {
  my ($segment) = @_;
  my (undef, $offsets, $headers) = @{$game{songs}{$song}};
  my $at = $headers + byte($offsets + $segment);
  my ($triangle, $square, $noise, $sample) = map { byte($at + $_) } 3 .. 6;
  ($noise, $sample) = $game{percussion}->($song) ? (0, $noise) : ($noise, 0) if $game{percussion};
  my $data = word($at + 1);
  return (byte($at), $data, $data + $square, $data, map { $_ ? $data + $_ : undef } $triangle, $noise, $sample);
}

# A quarter note is entry 8 of the lengths, or twice that where it would be faster than 225 bpm
sub quarter {
  my ($table) = @_;
  my $quarter = byte($game{lengths} + $table + 8);
  return $quarter * ($game{songs}{$song}[4] || ($quarter < 16 ? 2 : 1));
}

sub period {
  my ($note) = @_;
  my $period = word($game{periods} + $note % 24) >> 2 + int($note / 24);
  return $period - ($note >= 0x38 ? 1 : 0);
}

# Loudest level in the first frames of a note
sub level {
  my ($sound, $length, $frames) = @_;
  my $last = $length < 19 ? 22 : 63;
  my ($level) = sort {$b <=> $a} map { byte($game{sounds}->($sound, $length) + $last - $_) & 0xf } 0 .. ($frames < 8 ? $frames : 8) - 1;
  return $level;
}

# Returns how far each track is read, the notes of each voice as [frame, length, byte, level, byte it slides from], the tempos as [frame, frames per quarter note],
# and the first and last frame + 1 of the loop, if there is one
sub play {
  my ($segments, $loop) = @{$game{songs}{$song}[3]};
  my @notes = map { [] } @VOICES;
  my (@length, @sound, @tempos, @starts, %read);
  my $frame = 0;
  foreach my $segment (@$segments) {
    my ($table, undef, @p) = header($segment);
    my $length = sub { return byte($game{lengths} + $table + ($_[0] & 0xf)); };
    push @starts, $frame;
    my $end;
    foreach my $v (1, 0, 2 .. 4) {
      my ($p, $from, $at) = ($p[$v], undef, $frame);
      next unless $p;
      while (!defined $end || $at < $end) {
        my $c = byte($p++);
        $read{$p[$v]} = $p if $p > ($read{$p[$v]} || 0);
        if ($c == 0xff && $game{slides}) {
          $p++;
          next;
        }
        if ($c >= 0x80) {
          ($length[$v], $sound[$v]) = (&$length($c), $c & 0xf0);
          $c = byte($p++);
        }
        if ($c == 0) {
          if ($v == 1) {
            $end = $at;
            last;
          }
          $p = $p[$v] if $v > 2;
          $at += $game{silence} || $length[$v] if $v == 2;
          next;
        }
        while ($v < 2 && $game{slides} && byte($p) == 0xff) {
          $from = $c;
          $c = byte($p + 1);
          $p += 2;
        }
        $read{$p[$v]} = $p if $p > $read{$p[$v]};
        my $frames = defined $end && $at + $length[$v] > $end ? $end - $at : $length[$v];
        die sprintf "length 0 in song %02x at %04x\n", $song, $p unless $frames;
        # A track that is a frame shorter than that of square 2 starts its first note, or the next track's, again
        last if $frames == 1 && $length[$v] > 1;
        push @{$notes[$v]}, [$at, $frames, $c, $v < 2 ? level($sound[$v], $length[$v], $frames) : 9, $from] unless $c == 0x7e || $v == 3 && $c == 1;
        $from = undef;
        $at += $length[$v];
      }
    }
    # Lengths are rounded to frames, so a segment can be a frame longer than its notes are meant to be.  It is written a little faster
    my $quarter = quarter($table);
    my $sixteenths = int(4 * ($end - $frame) / $quarter + 0.5);
    $quarter = 4 * ($end - $frame) / $sixteenths if abs(4 * ($end - $frame) / $quarter - $sixteenths) < 0.1 * $sixteenths / 4;
    push @tempos, [$frame, $quarter] unless @tempos && $tempos[-1][1] == $quarter;
    $frame = $end;
  }
  return (\%read, \@notes, \@tempos, defined $loop ? [$starts[$loop], $frame] : []);
}

sub write_midi {
  my ($file) = @_;
  my (undef, $voices, $tempos, $loop) = play();
  my $ticks = sub { my ($frame) = @_;
                    my $time = 0;
                    foreach my $i (0 .. $#$tempos) {
                      my ($start, $quarter) = @{$tempos->[$i]};
                      last if $start >= $frame;
                      my $end = $i < $#$tempos && $tempos->[$i + 1][0] < $frame ? $tempos->[$i + 1][0] : $frame;
                      $time += ($end - $start) * $PPQ / $quarter;
                    }
                    return int($time + 0.5);
                  };
  my @e = map { [['track_name', 0, $_]] } @VOICES;
  foreach my $v (0 .. 4) {
    foreach (@{$voices->[$v]}) {
      my ($frame, $length, $c, $level, $from) = @$_;
      my $start = &$ticks($frame);
      my ($key, $channel) = ($c / 2 + ($v == 2 ? 24 : 36), $v);
      if ($v > 2) {
        ($key, $channel) = ($game{(qw(drums samples))[$v - 3]}{$c}, 9);
        die sprintf "no drum %02x for voice %d in song %02x\n", $c, $v, $song unless defined $key;
        next unless $key;
        $level = 12 if $v == 4;
      }
      # Only the low byte of the period slides, by 1 every 4 frames
      if (defined $from && (my $steps = (period($from) & 0xff) - (period($c) & 0xff)) > 0) {
        push @{$e[$v]}, map { ['control_change', 0, $v, @$_] } [101, 0], [100, 0], [6, $BEND_RANGE] unless grep { $_->[0] eq 'control_change' } @{$e[$v]};
        my $period = period($c);
        foreach my $step (0 .. $steps) {
          last if $step * 4 >= $length;
          my $bend = 12 * log(($period + 1) / ($period + 1 + $steps - $step)) / log(2);
          push @{$e[$v]}, ['pitch_wheel_change', &$ticks($frame + 4 * $step), $v, int(8191 * $bend / $BEND_RANGE)];
        }
        push @{$e[$v]}, ['pitch_wheel_change', &$ticks($frame + $length), $v, 0];
      }
      my $velocity = int(127 * sqrt($level / 15) + 0.5);
      push @{$e[$v]}, ['note', $start, &$ticks($frame + $length) - $start, $channel, $key, $velocity] if $velocity;
    }
  }
  my @tracks = [map { ['set_tempo', &$ticks($_->[0]), int($_->[1] * 1e6 / 60 + 0.5)] } @$tempos];
  push @{$tracks[0]}, ['marker', &$ticks($loop->[0]), 'loopStart'], ['marker', &$ticks($loop->[1]), 'loopEnd'] if @$loop;
  push @tracks, grep { @$_ > 1 } @e;
  my $opus = MIDI::Opus->new({format => 1, ticks => $PPQ});
  $opus->tracks(map { MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r($_)}) } @tracks);
  $opus->write_to_file($file);
}

sub write_text {
  my ($file) = @_;
  open my $out, '>', $file or die "couldn't open $file: $!\n";
  my ($segments, $loop) = @{$game{songs}{$song}[3]};
  printf $out "Song %02x: segments %s%s\n", $song, join(' ', map { sprintf '%02x', $_ } @$segments),
    defined $loop ? sprintf(', repeat from %02x', $segments->[$loop]) : '';
  my ($read) = play();
  my %seen;
  foreach my $segment (@$segments) {
    my ($table, $data, @p) = header($segment);
    next if $seen{join ' ', $table, map { $_ || 0 } @p}++;
    printf $out "\nSegment %02x @ %04x: note lengths %02x\n", $segment, $data, $table;
    foreach my $v (grep { $p[$_] } 0 .. 4) {
      printf $out "\n%s @ %04x\n", $VOICES[$v], $p[$v];
      foreach my $p ($p[$v] .. $read->{$p[$v]} - 1) {
        my $c = byte($p);
        my $what = $c == 0 ? ($v == 0 ? 'Fall' : $v == 1 ? 'End' : $v == 2 ? 'Silence' : 'Repeat')
                 : $c == 0xff && $game{slides} ? 'Slide'
                 : $c >= 0x80 ? sprintf('Length %d', byte($game{lengths} + $table + ($c & 0xf))) . ($v < 2 ? sprintf ', sound %x', $c >> 4 : '')
                 : $v > 2 ? sprintf('Drum %02x', $c)
                 : $c == 0x7e ? 'Rest' : $NOTES[($c >> 1) % 12] . (int($c / 24) + ($v == 2 ? 1 : 2));
        printf $out "  %04x  %02x  %s\n", $p, $c, $what;
      }
    }
  }
  close $out;
}

1;
