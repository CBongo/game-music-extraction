#!/usr/bin/perl

# cab - May 16, 2001

use MIDI;
use FindBin;
use lib "$FindBin::Bin/..";
use NspcScore;
use POSIX "floor";

# Checked against the game's own driver with tools/nspc_driver_check.py

# microseconds per quarter note at tempo 1: a 4 ms timer, 256 / (2 * tempo)
# timer periods per tick, 16 ticks per quarter note
$tempo_factor = 4_000 * 128 * 16;

@songtitles = ("Powerup", "(1)Desert", "(2)Bubbles", "(3)Deja Vu",
			   "(4)The Moai", "(7)High Speed", "(5)Inferno", "(6)Garden",
			   "(6)Garden-copy", "(8)Factory", "(9)Organic",
			   "(1)Boss 1", "(3)Boss 3", "Death", "(2)Boss 2",
			   "(9)Boss 9 - Brain", "Weaponry", "Launch",
			   "King of Kings (high score)", "Title", "Continue",
			   "(6)Boss 6 - Laser Platform", "(4)Boss 4 - Big Laser",
			   "(8)Boss 8 - Spiderbot", "Powerup 2", "(7)Boss 7 - Missles",
			   "Secret Stage", "Credits", "(5)Boss 5 - Crystal Star");

@songtitles = map { ($_, $_) } @songtitles;
$songtitles[0x81] = "";
push @songtitles, ("FX", "FX", "FX", "FX", "FX");
$songtitles[0xa1] = "";
push @songtitles, ("FX", "Konami Sound", "FX", "FX", "FX", "FX");

@optext = ("Set patch", "Pan", "Pan fade", "Vibrato", "Pitch pattern",
           "Begin repeat/mod", "End repeat/mod", "Tempo", "nop",
           "nop", "Transpose (voice)",
           "Tremolo", "Tremolo off", "Volume", "Volume fade",
           "Call Subroutine", "Vibrato fade", "Slide after note",
           "Slide to note", "Slide off", "Detune",
           "nop (echo)", "nop (echo)",
           "nop (echo)", "nop (echo)",
           "Slide", "nop", "Envelope", "nop", "nop", "nop");

@notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B");

@patchmap = ( 38, 56, 7, 62, 52, 55, 0, 4, # 00-07
              68, 33, 0, 80, 41, 122, 39, 62, # 08-0F
              22, 90, 7, 50, -36, -40, -42, -46, # 10-17
              -49, -45, -48, -50, 0, 0, 0, 0, # 18-1F
              0, 0, 0);               # 20-22

# semitones from the note in the song data to the sound
@transp   = (-24, 0, 12, 0, 0, -24, 0, 0, # 00-07
              0, -12, 0, 0, 0, 0, -12, 0, # 08-0F
              0, 0, 0, 12);           # 10-13 (14 and up are drums)

if (@ARGV) {
  foreach (@ARGV) {
    $dosong[hex $_] = 1;
  }
} else {
  @dosong = (1,0) x (0x3a / 2);
  foreach (0x82 .. 0x86, 0xa2 .. 0xa7) {
    $dosong[$_] = 1;
  }
}  

open ROM, "< gradius3.smc" or die;
binmode ROM;  # or Windows turns 0D 0A into 0A

# spc data start addr
$spcdata = &decompress(0x0f8000);
open SPCBIN, "> g3spcde.bin" or die;
binmode SPCBIN;
print SPCBIN pack "v2", length($spcdata), 0x0400;
print SPCBIN $spcdata;
print SPCBIN pack "v2", 0, 0x400;
close SPCBIN;

# tables from spc code
@oplen  = unpack "C*", substr($spcdata, 0x0d7a - 0x400, 0x1f);
@durpcttbl = unpack "C*", substr($spcdata, 0x10e5 - 0x400, 8);
# drums: pan, volume to take off, note
@drumtbl = map { [unpack "C3", substr($spcdata, 0x0598 - 0x400 + 3 * $_, 3)] } 0 .. 15;
@voltbl = unpack "C*", substr($spcdata, 0x10ed - 0x400, 0x10);
@pantbl = unpack "C*", substr($spcdata, 0x10aa - 0x400, 0x16);

# song ptrs
seek ROM, &s2o(0x018937), 0;
read ROM, $buf, 0x3a * 2;
@sptr = map { $_ + 0x010000 } unpack "v*", $buf;
for ($i = 0; $i < 0x3a; $i++) {
    seek ROM, &s2o($sptr[$i]), 0;
    read ROM, $buf, 7;
    my ($type, $apucmd, $apudest, $src, $srcbank)
      = unpack "C2v2C", $buf;
    $src += $srcbank * 0x10000;
    #printf "Song %02x: %d %02x %04x %06x\n",
    #  $i, $type, $apucmd, $apudest, $src;
    $song[$i]{apucmd}  = $apucmd;
    $song[$i]{apudest} = $apudest;
    $song[$i]{src}     = $src;
}

# spc song ptrs
for ($i = 0x82; $i < 0xa8; $i++) {
    my ($apudest) 
      = unpack "v", substr($spcdata, (0x10fb - 0x400) + 2 * $i, 2);
    #printf "Song %02x: %02x %04x %06x\n",
    #  $i, $i, $apudest, -1;
    $song[$i]{apucmd}  = $i;
    $song[$i]{apudest} = $apudest;
    $song[$i]{src}     = -1;
    $i = 0xa1 if $i == 0x86;  # skip ahead
}

SONG:
for ($song = 0, $numdone = 0; $song < @dosong; $song++) {
  next unless $dosong[$song];

  printf STDERR "%02x ", $song;
  print STDERR "\n" if ++$numdone % 16 == 0;

  my (@out);
  open OUT, sprintf("> txt/%02X - %s", $song, $songtitles[$song]);
  printf OUT "Song %02x - %s:\n", $song, $songtitles[$song];

  # Pointers in the ROM songs are for a copy at 3000, also in those that go to 3C00
  my $songbase = $song[$song]{src} < 0 ? $song[$song]{apudest} : 0x3000;
  my $sdata;
  if ($song[$song]{src} < 0) {
    # spc song.  no length; copy everything to end - not so bad,
    # as spc songs are at the end of the spc data.
    $sdata = substr $spcdata, $songbase - 0x400;
  } else {
    # copy song data from ROM
    $sdata = &decompress($song[$song]{src});
  }

  # the driver plays these songs on eight voices, the others on six
  my $voices = $song[$song]{apucmd} >= 0xa0 ? 8 : 6;

  my $readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format,
                         substr($sdata, $start - $songbase, $len);
                     };
  
  #&hexdump($song[$song]{apudest}, $sdata);

  printf OUT "Song start: %04x\n", $songbase;

  my (@vtbls, @vused);
  my (%vtblat, @loop);  # index of the pattern at an address; patterns that repeat
  my $msptr = $songbase;
  my $rptcount = 0;
  for (;;) {
    my $vtbladdr = &$readsong("v", $msptr, 2);
    $msptr += 2;
    if ($vtbladdr < 0x100) {
      printf OUT "VTBL cmd: %04x\n", $vtbladdr;
      if ($vtbladdr) {
        # repeat; 0xff is forever
        my $vtblarg = &$readsong("v", $msptr, 2);
        printf OUT "VTBL loop arg: %04x\n", $vtblarg;
        @loop = ($vtblat{$vtblarg}, scalar @vtbls) if $vtbladdr == 0xff && !@loop;
        $msptr += 2;
      } else {
        # done.
        last;
      }
    } else {
      my @vtbl     = &$readsong("v8", $vtbladdr, 16);
      $vtblat{$msptr - 2} = @vtbls;
      push @vtbls, [@vtbl];
      printf OUT "VTBL: %04x\n", $vtbladdr;
      for (my $i = 0; $i < 8; $i++) {
        printf OUT "  %d:%04x", $i, $vtbl[$i];
        $vused[$i] = 1 if $vtbl[$i] && $i < $voices;
      }
      print OUT "\n";
    }
  }


  $opus = new MIDI::Opus ({'format' => 1, 'ticks' => 16});
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my $cevents = [];
  
  my $totaltime = 0;
  my $tempo = 0x10;
  push @{$cevents},
       ['set_tempo', 0, int($tempo_factor / int $tempo)];

  my @dur;
  my @durpct;
  my @volume = (0xff) x 8;
  my @velocity;
  my @pan = (0xa) x 8;
  my (@volfade, @panfade);
  # Each voice has its own tempo.  The first voice sets that of the file, and the
  # others get more or less than a tick of theirs in one of its ticks
  my @tempo = (0x10) x 8;
  my @channel = (0,1,2,3,4,5,6,7);
  my @held;  # the note that sounds, its line in the listing
  my @keyoff;  # when the driver ends it
  my @drums;  # drum notes of this tick
  my @inst = (0) x 8;
  my @t;  # transpose (from patch settings)
  my @transpose;
  my @substart;
  my @subret;
  my @subcount;
  my @rptaddr;
  my @rptcount;
  my @rptvol;  # what the passes of a repeat add to the volume
  my @rptpitch;  # and to the pitch, in 1/16 semitones
  my @drumpan;  # drums set the pan

  # shorthand array to access track events
  my @e;
  for ($v = 0; $v < 8; $v++) {
    @{$e[$v]} = [];
    next unless $vused[$v];
    push @{$e[$v]}, ['track_name', 0, "Voice $v"];
    push @{$e[$v]}, ['control_change', 0, $v, 0, 0]; # bank 0
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 7,
          int ($volume[$v] / 2)];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 10, &pan_cc($pan[$v])];
    $t[$v] = $transp[0] || 0;
  }
  # Drums share one channel, so their volume goes into the velocity
  push @{$cevents}, ['control_change', 0, 9, 7, 127];

  # a new note ends the one that sounds
  my $hold = sub { my ($v) = @_;
                   $held[$v][0][2] = $totaltime - $held[$v][0][1] if $held[$v];
                   $held[$v] = [$e[$v][-1], \$out[$v][-1]];
                 };
  # is the next note command a tie?  (0E79; follows subroutines, not repeats)
  my $tied = sub { my ($p, $v) = @_;
                   my $left = $subcount[$v] || 0;
                   my ($start, $ret) = ($substart[$v], $subret[$v]);
                   for (;;) {
                     my $cmd = &$readsong("C", $p, 1);
                     while ($cmd && $cmd < 0x80) {
                       $cmd = &$readsong("C", ++$p, 1);
                     }
                     if (!$cmd) {
                       return 0 unless $left;
                       return 0 if --$left == 0 && $v >= 6;
                       $p = $left ? $start : $ret;
                     } elsif ($cmd == 0xef) {
                       $p = &$readsong("v", $p + 1, 2);
                     } elsif ($cmd < 0xe0) {
                       return $cmd == 0xc8;
                     } else {
                       $p += 1 + $oplen[$cmd - 0xe0];
                     }
                   }
                 };

  my @vtbltime;  # when each pattern starts

  VTBL:
  for ($vtblnum = 0; $vtblnum < @vtbls; $vtblnum++) {
    $vtbltime[$vtblnum] = $totaltime;
    my @vtbl = @{$vtbls[$vtblnum]};
    my @p = @vtbl;
    my @nexttime = (1) x 8;
    # a new pattern ends subroutines and voice fades.  A note that the end of the
    # pattern cut off sounds until its voice has another note or rest
    @subcount = @volfade = @panfade = @keyoff = ();
    
    for (;; $totaltime++) {
      my @step = map { $_ / $tempo } @tempo;
      VOICE:
      for (my $v = 0; $v < $voices; $v++) {
        next unless $p[$v];  # skip inactive voice
        $nexttime[$v] -= $step[$v];
        $step[$v] = 0;  # for the redo
        if ($nexttime[$v] > 1e-6) {  # wait for next time to come
          if ($held[$v] && $keyoff[$v] && $keyoff[$v] == $totaltime) {
            $held[$v][0][2] = $totaltime - $held[$v][0][1];
            $held[$v] = undef;
          }
          next;
        }
#printf STDERR "time $totaltime v$v p=%04x\n", $p[$v];
        push @{$out[$v]}, sprintf "      %04X: ", $p[$v];
        my $out = \$out[$v][-1];
        
        my $cmd = &$readsong("C", $p[$v]++, 1);
        my $opcount = 0;
        $$out .= sprintf "%02X ", $cmd;
        $cmd = 0x100 if $cmd == 0;  # hack for end repeat

        if ($cmd < 0x80) {
          $dur[$v] = $cmd;
          my $op1 = &$readsong("C", $p[$v]++, 1);
          $$out .= sprintf "%02X ", $op1;
          $opcount++;
          if ($op1 < 0x80) {
            $durpct[$v] = $durpcttbl[$op1 >> 4];
            $velocity[$v] = (($voltbl[$op1 & 0xf] + ($rptvol[$v] || 0)) & 0xff) >> 1;
            $cmd = &$readsong("C", $p[$v]++, 1);
            $$out .= sprintf "%02X ", $cmd;
            $opcount++;
          } else {
            $cmd = $op1;
          }
        }
        if ($cmd < 0xe0) {
          # note
          $$out .= "   " x (4-$opcount) . "  ";
          my $notedesc;
          
          # When the driver keys the note off.  FF + 1 is 0 in 8 bits, so both the
          # highest and the lowest ratio hold the note until the next one starts,
          # also through rests
          my $notedur = $dur[$v] * (($durpct[$v] && $durpct[$v] + 1) & 0xff) >> 8;
          $notedur = $dur[$v] - 2 if $notedur > $dur[$v] - 2 && $dur[$v] > 2;
          
          if ($cmd == 0xc8) {
          	# tie
            $notedesc = "Tie";
            $held[$v][0][6] += $dur[$v] if $held[$v];
          } elsif ($cmd == 0xc9) {
          	# rest
          	$notedesc = "Rest";
          } elsif ($cmd < 0xca) {
          	# note
            $cmd &= 0x7f;
            my ($octave, $note) = (int($cmd/0xc), $cmd % 0xc);
            my $mnote = 12 * ($octave + 2) + $note + $t[$v]
            					+ ($transpose[$v] || 0)
            					+ floor(($rptpitch[$v] || 0) / 16 + 0.5);
            push @{$e[$v]}, ['note', $totaltime, $notedur, $channel[$v],
            	 $mnote, $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            $notedesc = sprintf "Note %-3s (%02X)",
            				 $notes[$note] . ($octave + 2), $mnote;
          } else {
            # percussion note
            my $drum = $cmd - 0xca;
            $inst[$v] = $drum + 0x14;
            if ($drumpan[$v]) {
              $pan[$v] = $drumtbl[$drum][0];
              push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
                               &pan_cc($pan[$v])];
            }
            push @{$e[$v]}, ['note', $totaltime, $notedur, 9,
            	 -$patchmap[$inst[$v]], $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            push @drums, [$v, $e[$v][-1], $drumtbl[$drum][1]];
            $notedesc = sprintf "Perc %02X", $drum;
          }
          $nexttime[$v] += $dur[$v];
          # The driver looks ahead: a tie that follows keeps the note
          $keyoff[$v] = !$notedur || &$tied($p[$v], $v) ? undef : $totaltime + $notedur;
          $$out .= sprintf "%-15s Dur %02X (%02X)",
          					$notedesc, $dur[$v], $notedur;
        } else {
          # command
          my $oplen = $cmd == 0x100 ? 0 : $oplen[$cmd - 0xe0];
          my (@op) = &$readsong("C*", $p[$v], $oplen);
          $p[$v] += $oplen;
          $$out .= join("", map { sprintf "%02X ", $_ } @op);
		  $$out .= "   " x (4-$oplen) . "  "
		  				 . ($cmd == 0x100 ? "End repeat/return"
		  				 	 : $optext[$cmd - 0xe0]);
		  
          if ($cmd == 0xe0) {
            # set patch
            $inst[$v] = $op[0];
            $t[$v] = $transp[$op[0]] || 0;
            push @{$e[$v]}, ['patch_change', $totaltime, $v, $patchmap[$op[0]]];
		  } elsif ($cmd == 0xe1) {
	  		# pan
	  		$drumpan[$v] = $op[0] == 0xff if $op[0] >= 0x80;
	  		$pan[$v] = $op[0] >= 0x80 ? 0xa : $op[0] & 0x1f;  # bit 6: invert
	  		push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
	  						 &pan_cc($pan[$v])];
		  } elsif ($cmd == 0xe2) {
	  		# pan fade - $op0 = duration, $op1 = target
	  		$panfade[$v] = &fade($pan[$v], @op);
          } elsif ($cmd == 0xe5) {
            $rptaddr[$v] = $p[$v];
            $rptcount[$v] = 0;
          } elsif ($cmd == 0xe6) {
            if (++$rptcount[$v] == $op[0]) {
              $rptcount[$v] = $rptvol[$v] = $rptpitch[$v] = 0;
            } else {
              $rptvol[$v] += $op[1];
              $rptpitch[$v] += unpack "c", pack "C", $op[2];
              $p[$v] = $rptaddr[$v];
            }
          } elsif ($cmd == 0xe7) {
            # tempo
            $tempo[$v] = $op[0];
            if ($op[0] != $tempo && !grep { $p[$_] } 0 .. $v - 1) {
              $tempo = $op[0];
              push @{$cevents},
	            ['set_tempo', $totaltime, int($tempo_factor / $tempo)];
            }
      	  } elsif ($cmd == 0xed) {
			# volume
			$volume[$v] = $op[0];
          	push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 7,
          			int ($volume[$v] / 2)];
          } elsif ($cmd == 0xee) {
          	# volume fade
          	$volfade[$v] = &fade($volume[$v], @op);
		  } elsif ($cmd == 0xea) {
		  	# transpose (voice)
		  	$transpose[$v] = unpack "c", pack "C", $op[0];
          } elsif ($cmd == 0xef) {
            # gosub
            $subret[$v] = $p[$v];
            $subcount[$v] = $op[2];
            $substart[$v] = 0x100 * $op[1] + $op[0];
            $p[$v] = $substart[$v];
          } elsif ($cmd == 0x100) {
            # end repeat/return
            if ($subcount[$v]) {
              if (--$subcount[$v] > 0) {
              	$p[$v] = $substart[$v];
              } else {
                $p[$v] = $subret[$v];
                $substart[$v] = 0;
                $subret[$v] = 0;
              }
            } else {
              # The next pattern replaces the notes of this tick
              foreach my $w (grep { $held[$_] && $held[$_][0][1] == $totaltime } 0..7) {
                my ($note, $line) = @{$held[$w]};
                @{$e[$w]} = grep { $_ != $note } @{$e[$w]};
                @drums = grep { $_->[1] != $note } @drums;
                $$line =~ s/Note|Perc/Cut /;
                $held[$w] = undef;
              }
              next VTBL;
            }
          } # cmd switch
          redo VOICE;  # keep going till we hit a note command
        }  # cmd/note switch
      } # for v

      # the first step of a fade comes in the tick of its command
      foreach my $v (grep { $vused[$_] } 0..7) {
        if ($volfade[$v]) {
          ($volume[$v], $volfade[$v]) = &fade_step($volfade[$v]);
          push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 7,
          		int ($volume[$v] / 2)];
        }
        if ($panfade[$v]) {
          ($pan[$v], $panfade[$v]) = &fade_step($panfade[$v]);
          push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
          		&pan_cc($pan[$v])];
        }
      }
      # volume commands of later voices in the same tick count too
      foreach (@drums) {
        my ($v, $note, $less) = @$_;
        # A drum has an amount taken off the volume of both sides, after the
        # driver has squared it
        my $velocity = $note->[5] * $volume[$v] / 255;
        my ($full, $rest) = (0, 0);
        foreach my $side ($pan[$v], 20 - $pan[$v]) {
          my $level = $pantbl[$side] * ($velocity / 127) ** 2;
          $full += $level ** 2;
          $rest += ($level - $less) ** 2 if $level > $less;
        }
        $note->[5] = int($velocity * ($full ? $rest / $full : 0) ** 0.25 + 0.5) || 1;
      }
      @drums = ();
    } # for totaltime
  } # foreach vtbl

  # the end of the song also ends the notes
  foreach (grep { $_ } @held) {
    $_->[0][2] = $totaltime - $_->[0][1];
  }

  $ctrack->events_r(MIDI::Score::score_r_to_events_r($cevents));
  for ($v = 0; $v < 8; $v++) {
  	printf OUT "    Voice %d:\n", $v;
  	print OUT join("\n", @{$out[$v]}), "\n";
  	
    push @{$opus->tracks_r},
    	new MIDI::Track ({'events_r'
    						 => MIDI::Score::score_r_to_events_r($e[$v])});
  }
  &hexdump($songbase, $sdata);
  #$opus->dump({dump_tracks => 1});
  $opus->write_to_file(sprintf "mid/%02X - %s.mid",
  						 $song, $songtitles[$song]);
  $vtbltime[@vtbls] = $totaltime;
  NspcScore::write_score(sprintf("%02X - %s", $song, $songtitles[$song]),
                         $songtitles[$song], 16, $cevents, \@e,
                         @loop ? [map { $vtbltime[$_] } @loop] : undef);
} # foreach song

print STDERR "\n";
close OUT;

sub hexdump {
  my ($addr, $data, $line) = @_;
  $line ||= 16;

  for (my $p = 0; $p < length $data; $p += $line) {
    printf OUT "    %04x: ", $addr + $p;
    if ($line == 16) {
      print OUT join(' ', map {sprintf "%02x", ord }
			 split //, substr($data, $p, 8)),
  	  '  ', join(' ', map {sprintf "%02x", ord }
			 split //, substr($data, $p + 8, 8)), "\n";
    } else {
      print OUT join(' ', map {sprintf "%02x", ord }
			 split //, substr($data, $p, $line)), "\n";
    }
  }
}

# The driver's pan goes from 0 (right) to 20 (left), and its table holds the
# volume of the left side; the right side reads it from the other end.
sub pan_cc {
  my ($left, $right) = map {
    my $i = int $_;
    $pantbl[$i] + ($_ - $i) * (($pantbl[$i + 1] || 0) - $pantbl[$i]);
  } ($_[0], 20 - $_[0]);
  return int(atan2($right, $left) / atan2(1, 0) * 127 + 0.5);
}

# A fade is [value, change per tick, ticks left, target]
sub fade {
  my ($value, $ticks, $target) = @_;
  return $ticks ? [$value, ($target - $value) / $ticks, $ticks, $target] : undef;
}

# Returns the new value, and the fade unless it is over
sub fade_step {
  my ($fade) = @_;
  return ($fade->[3], undef) if --$fade->[2] <= 0;
  $fade->[0] += $fade->[1];
  return ($fade->[0], $fade);
}

sub s2o {
  my ($bank, $offs) = (int($_[0] / 0x10000), $_[0] % 0x10000);
  return $bank * 0x8000 + $offs - 0x8000 + 0x200;
}

sub decompress {
  my ($src) = @_;
  my ($buf, $out);

  seek ROM, &s2o($src), 0;
  read ROM, $buf, 2;
  my ($len) = unpack "v", $buf;
  read ROM, $buf, $len;  # might get a couple extra, no biggie
  my $p = 0;
  while ($p < $len - 2) {
    my ($op) = unpack "C", substr($buf, $p++, 1);
    my $qty = ($op & 0x1f) + 2;
#printf STDERR "%04x: op:%02x", length($out), $op;
    if ($op < 0x80) {
      # copy previously decompressed data
      $qty = ($op >> 2) + 2;
      my ($where) = unpack "C", substr($buf, $p++, 1);
#printf STDERR " where1=%04x", $where;
      $where = (((($op & 3) << 8) | $where) - 0x3df) & 0x3ff;
#printf STDERR " where2=%04x", $where;
      $where += int(length($out) / 0x400) * 0x400;
      $where -= 0x400 if $where > length $out;
#printf STDERR " where3=%04x qty=%02x", $where, $qty;
      # fast way breaks on overlapping writes
      #$out .= substr($out, $where, $qty);
      while ($qty-- > 0) {
        # the game's buffer holds zeros before the start of the data
        $out .= $where < 0 ? "\0" : substr($out, $where, 1);
        $where++;
      }
    } elsif ($op < 0xa0) {
      # straight copy
      $out .= substr($buf, $p, $qty - 2);
      $p += $qty - 2;      
    } elsif ($op < 0xc0) {
      # expand bytes to words
      $out .= join "", map { "\0$_" } split //, substr($buf, $p, $qty);
      $p += $qty;
    } elsif ($op < 0xe0) {
      # repeat byte
      $out .= substr($buf, $p++, 1) x $qty;
    } else {
      # zeros
      $out .= "\0" x $qty;
    }
#print STDERR "\n";
  }
  return $out;
}
