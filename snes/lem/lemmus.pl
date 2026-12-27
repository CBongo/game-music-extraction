#!/usr/bin/perl

# cab - March 2001

use MIDI;
use FindBin;
use lib "$FindBin::Bin/..";
use NspcScore;

# Checked against the game's own driver with tools/nspc_driver_check.py

# microseconds per quarter note at tempo 1: a 2 ms timer, 256 / tempo timer
# periods per tick, 24 ticks per quarter note
$tempo_factor = 2_000 * 256 * 24;

@optext = ("Set patch", "Pan", "Pan fade", "Vibrato", "Vibrato off", "nop",
           "Master vol fade", "Tempo", "Tempo fade",
           "Transpose (global)", "Transpose (voice)",
           "Tremolo", "Tremolo off", "Voice volume", "Voice volume fade",
           "Call Subroutine", "Vibrato fade", "Slide after note",
           "Slide to note", "Slide off", "Detune",
           "Set echo voices/volume", "Disable echo",
           "Set echo delay, fdbk, filter", "Echo vol fade",
           "Slide", "Set perc base patch", "fb", "fc", "fd", "fe");

@notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B");

# Each song has its own instrument table.  This is by ROM address of the sample:
# General MIDI program, or minus the drum key.  Drums without an entry are
# snares.
%patchmap = ();

# semitones from the note in the song data to the sound, by sample
%transp   = (
  0xda17a => 12, 0xda3e2 => 12, 0xdabda => 12, 0xdaf1e => 12,
  0xddcbe => 12, 0xfc5a8 => 12, 0xfd9ec => 12, 0xfdad4 => 12,
  0xfec78 => 12, 0xfef50 => 12, 0xff578 => 12,
  0xcb088 => 24, 0xd9a72 => 24, 0xe81e4 => 24,
);

if (@ARGV) {
  foreach (@ARGV) {
    $dosong[hex $_] = 1;
  }
} else {
  @dosong = (1) x 0x1c;
}  

open ROM, "< lemmings.smc" or die;
binmode ROM;  # or Windows turns 0D 0A into 0A

seek ROM, &s2o(0x00f1a1), 0;
read ROM, $buf, 0x1c * 8;
@songtitles = unpack "A8" x 0x1c, $buf;

seek ROM, &s2o(0x08d4c7), 0;

read ROM, $buf, 0x2d * 2;
@sptr = map { $_ + 0x080000 } unpack "v*", $buf;

for ($i = 0; $i < 0x1c; $i++) {
    read ROM, $buf, 7;
    my ($samp, $tbl) = unpack "v2", substr($buf, 3, 4);
    my ($song) = &unpack3(substr($buf, 0, 3));
    push @sdata, $song;
    push @samp, $samp + 0x080000;
    push @tbl, $tbl + 0x080000;
}

# spc data start addr
read ROM, $buf, 3;
$spcdata = &unpack3($buf) + 4; # skip len, addr

for ($i = 0; $i < 8; $i++) {
  read ROM, $buf, 4;
  my ($gsamp, $gdata) = unpack "v*", $buf;
  push @gsamp, $gsamp + 0x080000;
  push @gdata, $gdata + 0x080000;
}

seek ROM, &s2o($spcdata + 0xe31 - 0x800), 0;
read ROM, $buf, 0x1f;
@oplen = unpack "C*", $buf;
seek ROM, &s2o($spcdata + 0x1089 - 0x800), 0;
read ROM, $buf, 0x15;
@pantbl = unpack "C*", $buf;

SONG:
for ($song = 0, $numdone = 0; $song < @dosong; $song++) {
  next unless $dosong[$song];

  printf STDERR "%02x ", $song;
  print STDERR "\n" if ++$numdone % 16 == 0;

  my (@out);
  open OUT, sprintf("> txt/%02X - %s", $song, $songtitles[$song]);
  printf OUT "Song %02x - %s:\n", $song, $songtitles[$song];

  my $actsong = ($sptr[$song] - 0x08d521) / 7;
  my @sampptrs = &readsamp($samp[$actsong]);
  print OUT "  Samples: ", join(' ', map { sprintf "%06x", $_ } @sampptrs), "\n";
  my ($tblock) = &readblocks($tbl[$actsong], 1);
  print OUT "  Instrument block:\n";
  &hexdump(@{$tblock}, 6);
  # sample of each instrument
  my @sample = map { $sampptrs[ord substr $tblock->[1], $_ * 6, 1] }
    0 .. length($tblock->[1]) / 6 - 1;

  my $mem = "\0" x 0x10000;
  foreach my $block (&readblocks($sdata[$actsong], 0)) {
    substr($mem, $block->[0], length $block->[1]) = $block->[1];
  }
  my $songbase = unpack "v", substr($mem, 0x1800, 2);

  my $readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format, substr($mem, $start, $len);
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
        $vused[$i] = 1 if $vtbl[$i];
      }
      print OUT "\n";
    }
  }


  $opus = new MIDI::Opus ({'format' => 1, 'ticks' => 24});
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my $cevents = [];
  
  my $totaltime = 0;
  my $transpose = 0;  # global
  my $mvolume = 0xff;
  my $percbase = 0;
  my $tempo = 0x20;
  push @{$cevents},
       ['set_tempo', 0, int($tempo_factor / int $tempo)];

  my @dur;
  my @durpct;
  my @volume = (0xff) x 8;
  my @velocity;
  my @pan = (0xa) x 8;
  my (@volfade, @panfade, $mvolfade, $tempofade);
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

  # shorthand array to access track events
  my @e;
  for ($v = 0; $v < 8; $v++) {
    @{$e[$v]} = [];
    next unless $vused[$v];
    push @{$e[$v]}, ['track_name', 0, "Voice $v"];
    push @{$e[$v]}, ['control_change', 0, $v, 0, 0]; # bank 0
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 7,
          int ($volume[$v] * $mvolume / 512)];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 10, &pan_cc($pan[$v])];
    $t[$v] = $transp{$sample[0]} || 0;
  }
  # Drums share one channel, so their volume goes into the velocity
  push @{$cevents}, ['control_change', 0, 9, 7, 127];

  # a new note ends the one that sounds
  my $hold = sub { my ($v) = @_;
                   $held[$v][0][2] = $totaltime - $held[$v][0][1] if $held[$v];
                   $held[$v] = [$e[$v][-1], \$out[$v][-1]];
                 };
  # is the next note command a tie?  (0F1C; follows subroutines)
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
                       $p = --$left ? $start : $ret;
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
      VOICE:
      for (my $v = 0; $v < 8; $v++) {
        next unless $p[$v];  # skip inactive voice
        if (--$nexttime[$v] > 0) {  # wait for next time to come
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
            $durpct[$v] = 2 * $op1 + ($op1 >> 1);  # percent
            $cmd = &$readsong("C", $p[$v]++, 1);
            $$out .= sprintf "%02X ", $cmd;
            $opcount++;
            if ($cmd < 0x80) {
              $velocity[$v] = $cmd;
              $cmd = &$readsong("C", $p[$v]++, 1);
              $$out .= sprintf "%02X ", $cmd;
              $opcount++;
            }
          } else {
            $cmd = $op1;
          }
        }
        if ($cmd < 0xe0) {
          # note
          $$out .= "   " x (4-$opcount) . "  ";
          my $notedesc;
          
          my $notedur = int($dur[$v] * $durpct[$v] / 256);
          $notedur = $dur[$v] - 2 if $notedur > $dur[$v] - 2;
          $notedur = 1 if $notedur < 1;
          
          if ($cmd == 0xc8) {
          	# tie
            $notedesc = "Tie";
            $held[$v][0][6] += $dur[$v] if $held[$v];
          } elsif ($cmd == 0xc9) {
          	# rest
          	$notedesc = "Rest";
          } elsif ($cmd < 0xca && ($patchmap{$sample[$inst[$v]]} || 0) >= 0) {
          	# note
            $cmd &= 0x7f;
            my ($octave, $note) = (int($cmd/0xc), $cmd % 0xc);
            my $mnote = 12 * ($octave + 2) + $note + $t[$v]
            					+ $transpose + ($transpose[$v] || 0);
            push @{$e[$v]}, ['note', $totaltime, $notedur, $channel[$v],
            	 $mnote, $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            $notedesc = sprintf "Note %-3s (%02X)",
            				 $notes[$note] . ($octave + 2), $mnote;
          } else {
            # percussion note, or a drum sample used as an instrument
            $inst[$v] = $cmd - 0xca + $percbase if $cmd >= 0xca;
            push @{$e[$v]}, ['note', $totaltime, $notedur, 9,
            	 -($patchmap{$sample[$inst[$v]]} || -38), $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            push @drums, [$v, $e[$v][-1]];
            $notedesc = sprintf "Perc %02X (%06X)", $cmd, $sample[$inst[$v]];
          }
          $nexttime[$v] = $dur[$v];
          # The driver looks ahead: a tie that follows keeps the note
          $keyoff[$v] = &$tied($p[$v], $v) ? undef : $totaltime + $notedur;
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
            if ($op[0] >= 0x80) {
              $op[0] = $op[0] - 0xca + $percbase;
            }
            $inst[$v] = $op[0];
            $t[$v] = $transp{$sample[$op[0]]} || 0;
            my $program = $patchmap{$sample[$op[0]]} || 0;
            push @{$e[$v]}, ['patch_change', $totaltime, $v, $program] if $program >= 0;
            $$out .= sprintf " (%06X)", $sample[$op[0]];
		  } elsif ($cmd == 0xe1) {
	  		# pan
	  		$pan[$v] = $op[0] & 0x1f;  # bits 7 and 6: invert left, right
	  		push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
	  						 &pan_cc($pan[$v])];
		  } elsif ($cmd == 0xe2) {
	  		# pan fade - $op0 = duration, $op1 = target
	  		$panfade[$v] = &fade($pan[$v], @op);
          } elsif ($cmd == 0xe6) {
          	# master volume fade
          	$mvolfade = &fade($mvolume, @op);
          } elsif ($cmd == 0xe7) {
            # tempo
            $tempo = $op[0];
            push @{$cevents},
	          ['set_tempo', $totaltime, int($tempo_factor / int $tempo)];
          } elsif ($cmd == 0xe8) {
            # tempo fade
            $tempofade = &fade($tempo, @op);
      	  } elsif ($cmd == 0xed) {
			# volume
			$volume[$v] = $op[0];
          	push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 7,
          			int ($volume[$v] * $mvolume / 512)];
          } elsif ($cmd == 0xee) {
          	# volume fade
          	$volfade[$v] = &fade($volume[$v], @op);
		  } elsif ($cmd == 0xe9) {
		  	# transpose (global)
		  	$transpose = unpack "c", pack "C", $op[0];
		  } elsif ($cmd == 0xea) {
		  	# transpose (voice)
		  	$transpose[$v] = unpack "c", pack "C", $op[0];
          } elsif ($cmd == 0xef) {
            # gosub
            $subret[$v] = $p[$v];
            $subcount[$v] = $op[2];
            $substart[$v] = 0x100 * $op[1] + $op[0];
            $p[$v] = $substart[$v];
          } elsif ($cmd == 0xfa) {
          	$percbase = $op[0];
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
      if ($tempofade) {
        ($tempo, $tempofade) = &fade_step($tempofade);
        push @{$cevents}, ['set_tempo', $totaltime, int($tempo_factor / int $tempo)];
      }
      my $mfading = $mvolfade;
      ($mvolume, $mvolfade) = &fade_step($mvolfade) if $mvolfade;
      foreach my $v (grep { $vused[$_] } 0..7) {
        if ($volfade[$v] || $mfading) {
          ($volume[$v], $volfade[$v]) = &fade_step($volfade[$v]) if $volfade[$v];
          push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 7,
          		int ($volume[$v] * $mvolume / 512)];
        }
        if ($panfade[$v]) {
          ($pan[$v], $panfade[$v]) = &fade_step($panfade[$v]);
          push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
          		&pan_cc($pan[$v])];
        }
      }
      # volume commands of later voices in the same tick count too
      foreach (@drums) {
        my ($v, $note) = @$_;
        $note->[5] = int($note->[5] * $volume[$v] * $mvolume / 512 / 127 + 0.5) || 1;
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
  #$opus->dump({dump_tracks => 1});
  $opus->write_to_file(sprintf "mid/%02X - %s.mid",
  						 $song, $songtitles[$song]);
  $vtbltime[@vtbls] = $totaltime;
  NspcScore::write_score(sprintf("%02X - %s", $song, $songtitles[$song]),
                         $songtitles[$song], 24, $cevents, \@e,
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

sub readsamp {
  my ($addr) = @_;
  my ($buf, @sampptrs);

  seek ROM, &s2o($addr), 0;
  while (1) {
    read ROM, $buf, 3;
    my ($s) = unpack3($buf);
    last if $s % 0x10000 == 0;
    push @sampptrs, $s;
  }
  return @sampptrs;
}
sub readblocks {
  my ($addr, $single) = @_;
  my ($buf, @blocks);

  seek ROM, &s2o($addr), 0;
  while (1) {
    read ROM, $buf, 4;
    my ($len, $addr) = unpack "v*", $buf;
    last if $len == 0;
    read ROM, $buf, $len;
    push @blocks, [ $addr, $buf ]; 
    last if $single;
  }
  return @blocks;
}

sub s2o {
  my ($bank, $offs) = (int($_[0] / 0x10000), $_[0] % 0x10000);
  return $bank * 0x8000 + $offs - 0x8000;
}
sub unpack3 {
  my ($lo, $mid, $hi) = map { ord } split //, $_[0];
  return $lo + 0x100 * $mid + 0x10000 * $hi;
}
