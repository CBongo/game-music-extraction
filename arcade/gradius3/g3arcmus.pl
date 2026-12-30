#!/usr/bin/perl

# cab - Mar 15, 2026

use MIDI;
use JSON::PP;

$tempo_factor = 24_606_720; # timer B is 4.005ms; 60M is std MIDI divisor
                            # voice is processed every 256/tempo ticks
                            # quarter note is 24 ticks
$ticks = 48;                # MIDI ticks per quarter: some voices have twice the tempo of the first

# song commands are 0x80-0xa3
$songcount = 35;

# titles starting at song command 0x80
@songtitles = ("Departure for Space (start 1)", "Sand Storm (stage 1)",
        "Crystal Labyrinth (stage 9)", "Boss on Parade 3 (stage 10a)",
        "Easter Stone (stage 5)", "Aqua Illusion (stage 2)",
        "In the Wind (stage 3a)", "Game Over", "King of Kings",
        "Invitation (weapon select)", "Mechanical Base (stage 10b1)",
        "Cosmo Plant (stage 8)", "Prelude of Legend (title)",
        "Boss on Parade 1 (stage 10a)", "Boss on Parade 2 (stage 10a)",
        "A Long Time Ago (stage 3 hidden)", "Unused 1",
        "Challenger 1985 (Gradius 1 BGM 1)", "Power of Anger (Salamander BGM 1)",
        "Poison of Snake (Salamander BGM 2)", "Unused 2", "Dark Force (final boss)",
        "Aircraft Carrier (Gradius 1 BGM 2)", "High Speed Dimension (stage 4)",
        "Try to Star (start 2)", "Underground (stage 3b)",
        "Escape to the Freedom (stage 10b3)", "Dead End Cell (stage 6)",
        "Final Shot (stage 10b2)", "Fire Scramble (stage 7)",
        "Return to the Star (ending)", "Congratulations (beginner ending)",
        "Departure for space (introless)", "Unused 3", "Big explosion sfx"
        );
@oplen = (1,1,1,1,1,2,1,1,   # e0-e7
         1,1,1,1,5,4,1,1,   # e8-ef
         2,3,1,0,1,0,3,0,   # f0-f7
         3,0,0,0,0,0,0);    # f8-fe

# General MIDI programs of the FM patches, by the owner's ear.  an agent chose those
# of 16, 3f, 68 and 92 from a description, and of patches with nearly the settings of
# another one
%patchmap = (
  0x0c => 52,  # choir aahs: nearly the settings of 61
  0x16 => 9,  # glockenspiel: a very high, pure tone, with a melody
  0x17 => 8,  # celesta
  0x18 => 62,  # synth brass, harsher than a trumpet
  0x1a => 90,  # polysynth pad, brash
  0x1c => 34,  # elec bass picked
  0x1d => 4,  # elec piano, too pure for a clavinet
  0x1e => 57,  # trombone
  0x25 => 84,  # charang lead, like a synth trumpet with heavy delayed vibrato
  0x2a => 84,  # like 25
  0x2c => 39,  # synth bass 2
  0x36 => 62,  # synth brass
  0x37 => 50,  # synth strings
  0x39 => 51,  # like 37
  0x3a => 84,  # like 25
  0x3f => 52,  # abrasive modulated synth, similar to 61
  0x40 => 5,  # smoother than 1d
  0x4d => 84,  # like 25, or a synth brass or trumpet
  0x4f => 56,  # like 50 with more vibrato
  0x50 => 56,  # trumpet
  0x54 => 57,  # trombone, a mid-bass line
  0x55 => 56,  # trumpet
  0x61 => 52,  # choir aahs
  0x68 => 113,  # agogo: like the bell of a cymbal, but at several pitches
  0x6b => 34,  # elec bass picked
  0x77 => 84,  # like 25
  0x81 => 57,  # nearly the settings of 1e
  0x82 => 56,  # trumpet
  0x83 => 57,  # trombone
  0x92 => 90,  # a synth, not very like a choir
  0x95 => 26,  # jazz guitar, or a muted one
  0x9f => 62,  # synth brass
  0xa0 => 29,  # overdriven guitar
  0xa4 => 62,  # nearly the settings of a5
  0xa5 => 62,  # synth brass
  0xa8 => 56,  # nearly the settings of 50
  0xb0 => 56,  # trumpet
    );
# the same for the pitched samples
%samplemap = (
  0x00000 => 38,  # like 07fda
  0x07fda => 38,  # synth bass, with a ring modulation
  0x10000 => 91,  # choir pad, the "synth of doom"
  0x2ab20 => 18,  # rock organ
  0x389b8 => 55,  # orchestra hit
    );

# the SNES sample that plays a patch's or sample's part in the ported songs, from
# tools/gradius3_ports.py --map.  a port has fewer sounds, so this is a hint for
# those that %patchmap and %samplemap don't name
%portpatch = (
  0x11 => 0x0b,  # 56 of 56 notes
  0x13 => 0x13,  # 116 of 158 notes
  0x16 => 0x02,  # 114 of 162 notes
  0x18 => 0x01,  # 446 of 446 notes
  0x1c => 0x00,  # 1798 of 2043 notes
  0x1d => 0x02,  # 1987 of 2981 notes
  0x24 => 0x0e,  # 192 of 242 notes
  0x2a => 0x01,  # 176 of 176 notes
  0x40 => 0x02,  # 155 of 179 notes
  0x4c => 0x0b,  # 100 of 100 notes
  0x4f => 0x01,  # 377 of 377 notes
  0x50 => 0x01,  # 150 of 230 notes
  0x54 => 0x0f,  # 48 of 48 notes
  0x61 => 0x04,  # 64 of 74 notes
  0x65 => 0x00,  # 98 of 98 notes
  0x67 => 0x04,  # 210 of 210 notes
  0x69 => 0x00,  # 322 of 322 notes
  0x6b => 0x00,  # 2573 of 2725 notes
  0x6e => 0x0e,  # 502 of 522 notes
  0x6f => 0x0c,  # 386 of 495 notes
  0x72 => 0x08,  # 54 of 84 notes
  0x77 => 0x08,  # 192 of 248 notes
  0x7a => 0x0b,  # 144 of 144 notes
  0x7d => 0x04,  # 112 of 112 notes
  0x7e => 0x00,  # 484 of 500 notes
  0x90 => 0x0c,  # 235 of 235 notes
  0x91 => 0x01,  # 157 of 159 notes
  0x92 => 0x04,  # 48 of 63 notes
  0x94 => 0x01,  # 314 of 318 notes
  0x97 => 0x0e,  # 157 of 157 notes
  0x98 => 0x0e,  # 128 of 128 notes
  0x99 => 0x0e,  # 46 of 46 notes
  0x9a => 0x0e,  # 126 of 126 notes
  0xa4 => 0x01,  # 208 of 208 notes
  0xa8 => 0x01,  # 234 of 372 notes
    );
%portsample = (
  0x07fda => 0x00,  # 97 of 97 notes
  0x10000 => 0x04,  # 141 of 158 notes
    );
# General MIDI programs of the SNES samples, from snes/gradius3/g3mus.pl.  those
# not here have no name yet
%snes_gm = (0x00 => 38, 0x01 => 56, 0x02 => 7, 0x03 => 62, 0x04 => 52, 0x05 => 55,
            0x07 => 4, 0x08 => 68, 0x09 => 33, 0x0b => 80, 0x0c => 41, 0x0e => 39,
            0x0f => 62, 0x10 => 22, 0x11 => 90, 0x12 => 7, 0x13 => 50);

# patches that sound an octave below their notes: measured, and the port agrees, or for
# 2c and 95 the owner's name (a bass and a guitar)
%patchkeys = map {$_ => -12} (0x11, 0x1c, 0x2c, 0x65, 0x69, 0x6b, 0x95);

# FM drum sounds as kit << 4 | sound => General MIDI drum, from their pitch and
# spectrum when played alone.  a sound that isn't here is silent
%fmdrums = (
  0x11 => 36, 0x12 => 38, 0x13 => 42, 0x14 => 46,              # kick snare hihat open hihat
  0x15 => 50, 0x16 => 47, 0x17 => 43, 0x18 => 41,              # toms, high to low
  0x21 => 36, 0x22 => 38, 0x23 => 42,
  0x24 => 43, 0x25 => 45, 0x26 => 47, 0x27 => 50,              # toms, low to high
  0x2d => 49, 0x2e => 49, 0x2f => 49,                          # explosion
    );

# PCM drum samples: start in the PCM ROMs => General MIDI drum
%pcmdrums = (
  0x1efdb => 36, 0x20000 => 38, 0x0bfab => 40,                 # kick, snare, lower snare
  0x361c5 => 50, 0x25efe => 47, 0x1c5fd => 43,                 # toms, high to low
  0x2f004 => 42, 0x30000 => 46, 0x28524 => 51, 0x3c1ad => 49,  # hihat, open hihat, ride, crash
  0x17f92 => 39,                                               # long noise, maybe a clap
    );
$lowtom_step = 0xfcc;  # the lowest tom is the third one, played slower

# pitched PCM samples: start in the PCM ROMs => MIDI key for entry 0 of the step
# table, from the period of the waveform.  -25 if not here
%pcmkeys = (0x07fda => -37, 0x23c0f => -37);

# how much softer than an FM patch without attenuation, in dB, measured with
# tools/gradius3_levels.py.  for drums, next to the same drums in General MIDI
$pcm_db = 8;
$pcmdrum_db = 11;
@fmdrum_db = (0, 12.5, 6.5);  # by kit

if (@ARGV) {
  foreach (@ARGV) {
    $dosong[hex($_) - 0x80] = 1;
  }
} else {
  @dosong = (1) x $songcount;
}

open ROM, "< rom/945_r05.d9" or die;
binmode ROM;
read ROM, $buf, 0x10000;  # slurp in the whole 64k
close ROM;

# finally, a place for a closure.  lisp class was fun AND useful.
$readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format,
                         substr($buf, $start, $len);
                     };

# durtbl is actually at 183a but is effectively 1-based;
# zeroth element is not used
@durtbl = unpack "C*", substr($buf, 0x1839, 0xe);

for ($song = 0, $numdone = 0; $song < @dosong; $song++) {
  next unless $dosong[$song];

  printf STDERR "%02x ", $song + 0x80;
  print STDERR "\n" if ++$numdone % 16 == 0;

  # get song voice pointers from table at 0x3db6
  # 10 voices per song
  @song_vptrs = &$readsong("v*", 0x3db6 + 10*2*$song, 10 * 2);

  # first find how long each voice is, then read the notes.  a voice with a
  # shorter loop goes on until the longest one is done
  $transpose = 0;
  @global_level = (0, 0);  # FM, PCM
  $end = 0;
  @tempos = ();
  my @loops;     # [start, length] of the voices that repeat
  my $loop;      # of the one that is done last
  for my $v (0..9) {
    my $voice = &read_voice($v, 0);
    my $time = $voice->{time};
    push @loops, [$voice->{loop}, $time - $voice->{loop}] if defined $voice->{loop};
    next unless $time > $end;
    $end = $time;
    $loop = defined $voice->{loop} ? $loops[-1] : undef;
  }
  @tempos = ();
  $tempo_voice = -1;
  my @voices = map {&read_voice($_, $end)} 0..9;

  $opus = new MIDI::Opus ({'format' => 1, 'ticks' => $ticks});
  my $ctrack = new MIDI::Track;
  $ctrack->events_r(MIDI::Score::score_r_to_events_r(
    [map {['set_tempo', &midi_time($_->[0]), int($tempo_factor / $_->[1])]} @tempos]));
  push @{$opus->tracks_r}, $ctrack;

  # levels are attenuations.  the loudest pitched note gets velocity 112, or less
  # if a drum would need more than 127
  my $over = 40 * log(127 / 112) / log(10);
  my ($loudest) = sort {$a <=> $b} map {$_->{db} + ($_->{drum} ? $over : 0)} map {@{$_->{notes}}} @voices;

  for my $v (0..9) {
    my $channel = $v;
    $channel++ if $channel == 9;  # skip percussion channel
    my @tracks = ([], []);        # pitched notes, drums
    push @{$tracks[0]}, map {[$_->[0], &midi_time($_->[1]), $_->[0] eq 'text_event' ? () : $channel, @$_[2..$#$_]]}
      @{$voices[$v]{events}};
    foreach my $n (@{$voices[$v]{notes}}) {
      my $start = &midi_time($n->{start});
      my $len = &midi_time($n->{stop}) - $start || 1;
      my $velocity = &velocity($loudest, $n->{db});
      push @{$tracks[$n->{drum}]}, ['note', $start, $len, $n->{drum} ? 9 : $channel, $n->{key}, $velocity];
    }
    for my $drum (0, 1) {
      next unless grep {$_->[0] eq 'note'} @{$tracks[$drum]};
      my $track = new MIDI::Track;
      $track->events_r(MIDI::Score::score_r_to_events_r(
        [['track_name', 0, "Voice $v" . ($drum ? " drums" : "")], @{$tracks[$drum]}]));
      push @{$opus->tracks_r}, $track;
    }
  }
  $opus->write_to_file(sprintf "mid/%02X - %s.mid", $song + 0x80, $songtitles[$song]);
  &write_score($loudest, $loop, @loops);
}

print STDERR "\n";


# write what a score needs, for tools/nspc_scores.py: also the full lengths of notes, and the loop.
# it has the loop twice, because an echo voice enters it later than the others
sub write_score {
  my ($loudest, $loop, @loops) = @_;
  my ($last) = sort {$b <=> $a} map {$_->[0]} @loops;
  my $quarter = 24 * 256 / $tempos[0][1];
  $transpose = 0;
  @global_level = (0, 0);
  @tempos = ();
  $tempo_voice = -1;
  # read on for some quarters, because a voice that is done shortly before the end doesn't start again
  my @voices = map {&read_voice($_, $loop ? $last + 2 * $loop->[1] + 4 * $quarter : $end)} 0..9;
  my ($start, $stop) = (0, $end);
  if ($loop) {
    # voices may reach their loop late but play the same notes before it, so go by the notes
    my @starts = sort {$a <=> $b} map {$_->[0]} grep {abs($_->[1] - $loop->[1]) < 1} @loops;
    ($start) = grep {&repeats($_, $loop->[1], @voices)} @starts;
    $start //= $starts[0];
    $stop = $start + 2 * $loop->[1];
  }
  my @data;
  for my $v (0..9) {
    my @notes = map {
      my $begin = &midi_time($_->{start});
      my $velocity = &velocity($loudest, $_->{db});
      {start => $begin, played => (&midi_time($_->{stop}) - $begin) || 1, full => (&midi_time($_->{end}) - $begin) || 1,
       pitch => $_->{key} + 0, velocity => $velocity, levels => [$velocity, $velocity],
       program => $_->{drum} ? undef : $_->{program} + 0, instrument => $_->{instrument}}
    } grep {$_->{start} < $stop - 1} @{$voices[$v]{notes}};
    push @data, {voice => $v, notes => \@notes} if @notes;
  }
  mkdir "xml";
  my $file = sprintf "xml/%02X - %s.json", $song + 0x80, $songtitles[$song];
  open my $out, ">", $file or die "$file: $!";
  print $out JSON::PP->new->canonical->encode(
    {title => $songtitles[$song], ticks => $ticks, voices => \@data, twice => $loop ? JSON::PP::true : JSON::PP::false,
     loop => $loop && [&midi_time($start), &midi_time($start + $loop->[1])],
     tempos => [map {[&midi_time($_->[0]), 60_000_000 * $_->[1] / $tempo_factor]} @tempos]});
  close $out;
}

# do all voices play the same notes in both loops, except for the first half of the first one?
sub repeats {
  my ($start, $length, @voices) = @_;
  for my $voice (@voices) {
    my (%first, %second);
    for my $n (@{$voice->{notes}}) {
      my $time = $n->{start} - $start;
      $first{$n->{key}, int($time + 0.5)} = 1 if $time > $length / 2 - 2 && $time < $length + 2;
      $second{$n->{key}, int($time - $length + 0.5)} = 1 if $time > 1.5 * $length - 2 && $time < 2 * $length + 2;
    }
    for ([\%first, \%second], [\%second, \%first]) {
      my ($these, $others) = @$_;
      for (keys %$these) {
        my ($key, $time) = split /$;/;
        next if $time < $length / 2 + 2 || $time > $length - 2;
        return 0 unless grep {$others->{$key, $time + $_}} -1..1;
      }
    }
  }
  return 1;
}

sub velocity {
  my ($loudest, $db) = @_;
  my $velocity = int(112 * 10 ** (($loudest - $db) / 40) + 0.5);
  return $velocity < 1 ? 1 : $velocity > 127 ? 127 : $velocity;
}

# play a voice once through its loop, or with $end until then.  times are in
# updates of the driver, one per tick of its timer
sub read_voice {
  my ($v, $end) = @_;
  my $pcm = $v >= 8;
  my $time = 0;
  my @notes;
  my @events;    # like MIDI::Score, without channel
  # the game clears all of a voice's counters when a song starts
  my ($octave, $kit, $level, $gate, $util_dur, $util_skip) = (0) x 6;
  my ($rptcount1, $rptcount8, $rptcount2, $rptaddr2, $rptcount4, $rptaddr4) = (0) x 6;
  my ($substart, $subret, $subcount) = (0) x 3;
  my ($ramprptcount, $ramptranspose, $ramplevel) = (0) x 3;
  my ($vtranspose, $vlevel) = (0) x 2;
  my ($patch, $sample, $program, $patchgate, $release) = (0) x 5;
  my $tempo = $tempos[0] ? $tempos[0][1] : 0x40;
  my %seen;
  my $looptime = -1;
  my $loop;      # time at which the loop starts

  for (my $p = $song_vptrs[$v]; $p; $p++) {
    last if $end && $end - $time < 256 / $tempo;  # less than a tick is left
    # the game plays a voice forever.  it has looped once it is back at a
    # command with all repeat counters as they were then
    my $state = join ",", $p, $rptcount1, $rptcount8, $rptcount2, $rptaddr2,
              $rptcount4, $rptaddr4, $subcount, $subret, $ramprptcount;
    if (exists $seen{$state}) {
      $loop //= $seen{$state};
      # don't start again just to fill the delay of an echo voice
      last if !$end || $time == $looptime || $end - $time < 24 * 256 / $tempo;
      $looptime = $time;
      %seen = ();
    } else {
      $seen{$state} = $time;
    }
    # sanity check
    last if $p < 0x5b11 || $p > 0xec92;

    my $cmd = &$readsong("C", $p, 1);
    if ($cmd < 0x10) {
      # set octave
      $octave = $cmd & 7;
    } elsif ($cmd < 0xe0) {
      # note
      my $dur = $util_dur || $durtbl[$cmd >> 4];
      $util_dur = 0;
      my $num = $cmd & 0xf;
      if ($num) {
        my %note = (start => $time, end => $time + $dur * 256 / $tempo, drum => $kit ? 1 : 0,
                    program => $program, instrument => sprintf($pcm ? "%05x" : "%02x", $pcm ? $sample : $patch));
        # each step takes 0.75 dB off (FM) or 1/127 of the volume (PCM)
        my $lower = $level;
        foreach ($global_level[$pcm], $vlevel, $ramplevel) {
          last if $lower > 0x7f;
          $lower = ($lower + $_) & 0xff;
        }
        $lower = 0x7f if $lower > 0x7f;
        my $sum = ($num + 12 * $octave + $vtranspose + $ramptranspose + $transpose) & 0xff;
        if ($pcm) {
          my $full = 0x7f;
          if ($kit) {
            my @props = &$readsong("C9", 0x3a83 + ($kit - 1) * 135 + $num * 9, 9);
            my $drum = &sample_start(@props);
            $note{key} = $pcmdrums{$drum};
            $note{key} = 41 if $drum == 0x1c5fd && $props[5] * 256 + $props[6] == $lowtom_step;
            push @events, ['text_event', $time, sprintf "Speech %05x", $drum] unless $note{key};
            ($full, $patchgate, $release) = @props[4, 7, 8];
          } else {
            $note{key} = $sum + (exists $pcmkeys{$sample} ? $pcmkeys{$sample} : -25);
          }
          my $volume = $full > $lower ? $full - $lower : 0;
          $note{db} = ($kit ? $pcmdrum_db : $pcm_db) + ($volume ? -20 * log($volume / 127) / log(10) : 99);
        } elsif ($kit) {
          $note{key} = $fmdrums{$kit << 4 | $num};
          $note{db} = 0.75 * $lower + $fmdrum_db[$kit];
        } else {
          $sum = $sum < 2 ? 0 : $sum - 2;
          $sum -= 12 while $sum >= 0x5e;
          # add 13 to convert from ym2151 key code to midi
          $note{key} = $sum + 13 + ($patchkeys{$patch} || 0);
          $note{db} = 0.75 * $lower + &carrier_db($patch);
        }
        # the key is released before the end
        my $on = $dur;
        my $off = $gate || ($pcm ? $patchgate : 0);
        $on -= int($dur * $off / 256) + 1 if $off && !$kit && (!$pcm || $release);
        $on = 0.5 if $on <= 0;
        $note{stop} = $time + $on * 256 / $tempo;
        $note{stop} = $end if $end && $note{stop} > $end;
        push @notes, \%note if $note{key};
      }
      $time += $dur * 256 / $tempo;
      $p += $util_skip;
      $util_skip = 0;
    } else {
      # command
      my $oplen = $oplen[$cmd - 0xe0];
      if ($cmd == 0xe5) {
        # variable length command
        while(1) {
          my ($opn) = &$readsong("C", $p+$oplen, 1);
          last if ($opn & 0xf0) == 0 or ($opn & 0xf) == 0;
          $oplen++;
        }
      }
      my (@op) = &$readsong("C*", $p+1, $oplen) if $oplen > 0;
      my $dest = 0x100 * $op[-1] + $op[-2];  # of jumps

      if ($cmd == 0xe0) {
        # drum kit, or 0 for pitched notes
        $kit = $op[0] if $op[0] < 0x10;
      } elsif ($cmd == 0xe1) {
        # tempo, of this voice only.  the first voice's is the tempo of the MIDI file
        $tempo = $op[0];
        $tempo_voice = $v unless @tempos;
        push @tempos, [$time, $tempo] if $tempo_voice == $v && !(@tempos && $tempos[-1][1] == $tempo);
      } elsif ($cmd == 0xe2) {
        # set patch
        if ($pcm) {
          # the game multiplies by 9 in 8 bits, and 82 has a patch too high for that
          my $offset = (($op[0] << 3 | $op[0] >> 5) + $op[0]) & 0xff;
          my @props = &$readsong("C9", 0x3a44 + $offset, 9);
          $sample = &sample_start(@props);
          ($patchgate, $release) = @props[7, 8];
          push @events, ['text_event', $time, sprintf "Sample %05x", $sample];
          $program = $samplemap{$sample} // $snes_gm{$portsample{$sample} // -1} // 0;
          push @events, ['patch_change', $time, $program];
        } else {
          $patch = $op[0];
          push @events, ['text_event', $time, sprintf "Patch %02x", $patch];
          $program = $patchmap{$patch} // $snes_gm{$portpatch{$patch} // -1} // 0;
          push @events, ['patch_change', $time, $program];
        }
      } elsif ($cmd == 0xe3) {
        $level = $op[0];
      } elsif ($cmd == 0xe4) {
        # part of each note, in 256ths, that is silent
        $gate = $op[0];
      } elsif ($cmd == 0xe5) {
        # utility duration: start with note duration
        my $note = shift @op;
        $util_dur = $durtbl[$note >> 4];
        # add in durations in remaining operands
        foreach $op (@op) {
          $util_dur += $durtbl[$op >> 4] if $op & 0xf0;
          $util_dur += $durtbl[$op & 0xf] if $op & 0xf;
        }
        # the next loop reads op 1 as a note and skips the others
        $util_skip = $oplen - 1;
        $oplen = 0;
      } elsif ($cmd == 0xe8) {
        $transpose = &get_transpose($op[0]);
      } elsif ($cmd == 0xe9) {
        $vtranspose = &get_transpose($op[0]);
      } elsif ($cmd == 0xea) {
        $global_level[$pcm] = &get_signed($op[0]);
      } elsif ($cmd == 0xeb) {
        $vlevel = &get_signed($op[0]);
      } elsif ($cmd == 0xec) {
        # repeat ramping note and/or level
        $ramprptcount ||= $op[0];
        if (--$ramprptcount > 0) {
          $ramptranspose += &get_transpose($op[1]);
          $ramplevel += &get_signed($op[2]);
          $p = $dest - $oplen - 1;
        } else {
          $ramprptcount = $ramptranspose = $ramplevel = 0;
        }
      } elsif ($cmd == 0xee) {
        # speed of an LFO (FM), or of the release (PCM)
        $release = $op[0] if $pcm;
      } elsif ($cmd == 0xef) {
        # pan: 1 = left, 2 = right, 3 = both
        push @events, ['control_change', $time, 10, (64, 0, 127, 64)[$op[0] & 3]] unless $pcm;
      } elsif ($cmd == 0xf0) {
        # goto
        $p = $dest - $oplen - 1; # added at end
      } elsif ($cmd == 0xf1) {
        # repeat F1: jumps on the last pass
        if ($rptcount1) {
          $p = $dest - $oplen - 1 if --$rptcount1 == 0;
        } else {
          $rptcount1 = $op[0] - 1;
        }
      } elsif ($cmd == 0xf2) {
        # begin repeat
        $rptcount2 = $op[0];
        $rptaddr2 = $p + $oplen;
      } elsif ($cmd == 0xf3) {
        # the count stays 1 after the last pass: 9C jumps back into a finished repeat
        if ($rptcount2 != 1) {
          $rptcount2--;
          $p = $rptaddr2 - $oplen;
        }
      } elsif ($cmd == 0xf4) {
        # begin repeat
        $rptcount4 = $op[0];
        $rptaddr4 = $p + $oplen;
      } elsif ($cmd == 0xf5) {
        # the count stays 1 after the last pass: 9C jumps back into a finished repeat
        if ($rptcount4 != 1) {
          $rptcount4--;
          $p = $rptaddr4 - $oplen;
        }
      } elsif ($cmd == 0xf6) {
        # gosub
        $subret = $p + $oplen;
        $subcount = $op[0];
        $substart = $dest;
        $p = $substart - $oplen - 1;
      } elsif ($cmd == 0xf7) {
        # return from subroutine
        if (--$subcount == 0) {
          $substart = 0;
          $p = $subret - $oplen;
        } else {
          $p = $substart - $oplen - 1;
        }
      } elsif ($cmd == 0xf8) {
        # repeat F8: like F1, with its own counter
        if ($rptcount8) {
          $p = $dest - $oplen - 1 if --$rptcount8 == 0;
        } else {
          $rptcount8 = $op[0] - 1;
        }
      } elsif ($cmd == 0xff) {
        # halt
        last;
      }
      $p += $oplen;
    }
  }
  return {time => $time, loop => $loop, notes => \@notes, events => \@events};
}

# driver updates to MIDI ticks, with the tempo changes of the first voice
sub midi_time {
  my ($time) = @_;
  my $t = 0;
  for my $i (0..$#tempos) {
    my ($from, $tempo) = @{$tempos[$i]};
    last if $from > $time;
    my $to = $i < $#tempos && $tempos[$i + 1][0] < $time ? $tempos[$i + 1][0] : $time;
    $t += ($to - $from) * $tempo / 256;
  }
  return int($t * $ticks / 24 + 0.5);
}

sub sample_start {
  my (@props) = @_;
  return ($props[0] & 3) << 17 | $props[1] << 16 | $props[2] << 8 | $props[3];
}

# attenuation of an FM patch in dB, from the total levels of its operators
# that are heard (the others change the tone)
sub carrier_db {
  my ($patch) = @_;
  my @props = &$readsong("C25", &$readsong("v", 0x27cd + 2 * $patch, 2), 25);
  # in the order of the patch: operators 1, 2, 3, 4
  my $heard = (8, 8, 8, 8, 10, 14, 14, 15)[$props[0] & 7];
  my $power = 0;
  for my $op (0..3) {
    $power += 10 ** (-0.075 * ($props[2 + 6 * $op] & 0x7f)) if $heard & 1 << $op;
  }
  return -10 * log($power) / log(10);
}

sub get_signed {
  my ($val) = @_;
  return $val & 0x80 ? -($val & 0x7f) : $val;
}

sub get_transpose {
  my ($val) = @_;
  my $t = (($val & 0x70) >> 4) * 12 + ($val & 0xf);
  $t = -$t if $val & 0x80;
  return $t;
}
