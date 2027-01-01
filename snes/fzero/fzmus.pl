#!/usr/bin/perl

# cab - 25 August, 2001

use MIDI;
use FindBin;
use lib "$FindBin::Bin/..";
use NspcScore;

# Checked against the game's own driver with tools/nspc_driver_check.py

# microseconds per quarter note at tempo 1: a 2 ms timer, 256 / tempo timer
# periods per tick, 48 ticks per quarter note
$tempo_factor = 2_000 * 256 * 48;

@songtitles = ("00", "Lights", "Ready", "You Lose", "Title", "Ranking", "06",
				"Ending", "Mute City", "Big Blue", "Sand Ocean", "Silence",
				"Port Town", "Red Canyon", "White Land 1", "White Land 2",
				"Fire Field", "Death Wind");

@optext = ("Set patch", "Pan", "Pan fade", "e3", "e4",
           "Master volume", "Master vol fade", "Tempo", "Tempo fade",
           "Transpose (global)", "Transpose (voice)", "eb", "ec",
           "Voice volume", "Voice volume fade", "Call Subroutine",
           "f0", "f1", "f2", "f3", "f4", "Set echo vbits/volume", 
           "Disable echo", "Set echo delay/feedback/filter",
           "Echo volume fade", "Portamento", "Set perc base patch");

@notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B");

@patchmap = ( 80, 4, 80, 56, 0, 57, 90, 27, # 00-07
              39, 0, 38, 80, 127, 127, 84, 71, # 08-0F
              73, -35, -38, 0, -38, -42, 80, 62, # 10-17
              37, 80, 17, 0, 117, 40, 80, 0, # 18-1F
              90, 80, 20);             # 20-22

@transp   = ( 0, 0, 0, 0, 0, 0, 0, 0, # 00-07
              0, 0, 0, 0, 0, 0, 0, 0, # 08-0F
              0, 0, 0, 0, 0, 0, 0, 0, # 10-17
              0, 0, 0, 0, 0, 0, 0, 0, # 18-1F
              0, 1, 0);               # 20-22

if (@ARGV) {
  foreach (@ARGV) {
    $dosong[hex $_] = 1;
  }
} else {
  # 00 stops the music, and 06 plays the song of the current track
  $dosong[$_] = 1 foreach (1..5, 7..0x11);
}  

open ROM, "< fzero.smc" or die;
binmode ROM;

# spc data start addr
$spcdata = &readrom(0x018000);
#open OUT, "> txt/memdump";
#&hexdump(0, $spcdata);
#close OUT;
close ROM;

# tables from spc code
@oplen     = unpack "C*", substr($spcdata, 0x0f1f, 0x1b);
@durpcttbl = unpack "C*", substr($spcdata, 0x500, 8);
@voltbl    = unpack "C*", substr($spcdata, 0x508, 0x10);
@pantbl    = unpack "C*", substr($spcdata, 0x116e, 0x15);

SONG:
for ($song = 0, $numdone = 0; $song < @dosong; $song++) {
  next unless $dosong[$song];

  printf STDERR "%02x ", $song;
  print STDERR "\n" if ++$numdone % 16 == 0;

  my (@out);
  open OUT, sprintf("> txt/%02X - %s", $song, $songtitles[$song]);
  printf OUT "Song %02x - %s:\n", $song, $songtitles[$song];

  my $songbase = unpack "v", substr($spcdata, 0x1fd6 + $song * 2, 2);

  # finally, a place for a closure.  lisp class was fun AND useful.
  my $readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format,
                         substr($spcdata, $start, $len);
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


  $opus = new MIDI::Opus ({'format' => 1, 'ticks' => 48});
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my $cevents = [];
  
  my $totaltime = 0;
  my $transpose = 0;  # global
  my $mvolume = 0xc0;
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
  my @held;  # note that a tie would make longer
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
    #push @{$e[$v]}, ['patch_change', 0, $v, $patchmap[0]];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 7,
          int ($volume[$v] * $mvolume / 512)];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 10, &pan_cc($pan[$v])];
    $t[$v] = $transp[0];
  }
  # Drums share one channel, so their volume goes into the velocity
  push @{$cevents}, ['control_change', 0, 9, 7, 127];

  my @vtbltime;  # when each pattern starts

  VTBL:
  for ($vtblnum = 0; $vtblnum < @vtbls; $vtblnum++) {
    $vtbltime[$vtblnum] = $totaltime;
    my @vtbl = @{$vtbls[$vtblnum]};
    my @p = @vtbl;
    my @nexttime = (1) x 8;
    # a new pattern ends subroutines and voice fades, and note lengths start anew
    @subcount = @volfade = @panfade = @held = ();
    
    for (;; $totaltime++) {
      VOICE:
      for (my $v = 0; $v < 8; $v++) {
        next unless $p[$v];  # skip inactive voice
        next if --$nexttime[$v] > 0;  # wait for next time to come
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
            $durpct[$v] = $durpcttbl[($op1 >> 4) & 0x7];
            $velocity[$v] = $voltbl[$op1 & 0xf] >> 1;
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
          
          my $notedur = int($dur[$v] * $durpct[$v] / 256);
          $notedur = $dur[$v] - 2 if $notedur > $dur[$v] - 2;
          $notedur = 1 if $notedur < 1;
          
          if ($cmd == 0xc8) {
          	# tie
            $held[$v][2] = $totaltime + $notedur - $held[$v][1] if $held[$v];
            $notedesc = "Tie";
            $held[$v][6] += $dur[$v] if $held[$v];
          } elsif ($cmd == 0xc9) {
          	# rest
          	$notedesc = "Rest";
          	$held[$v] = undef;
          } elsif ($cmd < 0xca && $patchmap[$inst[$v]] >= 0) {
          	# note
            $cmd &= 0x7f;
            my ($octave, $note) = (int($cmd/0xc), $cmd % 0xc);
            my $mnote = 12 * ($octave + $t[$v]+2) + $note 
            					+ $transpose + $transpose[$v];
            push @{$e[$v]}, ['note', $totaltime, $notedur, $channel[$v],
            	 $mnote, $velocity[$v], $dur[$v], $inst[$v]];
            $held[$v] = $e[$v][-1];
            $notedesc = sprintf "Note %-3s (%02X)",
            				 $notes[$note] . ($octave + 2), $mnote;
          } else {
            # percussion note, or a drum sample used as an instrument
            $inst[$v] = $cmd - 0xca + $percbase if $cmd >= 0xca;
            push @{$e[$v]}, ['note', $totaltime, $notedur, 9,
            	 -$patchmap[$inst[$v]], $velocity[$v], $dur[$v], $inst[$v]];
            $held[$v] = $e[$v][-1];
            push @drums, [$v, $held[$v]];
            $notedesc = sprintf "Perc %02X (%02X)", $cmd, $inst[$v];
          }
          $nexttime[$v] = $dur[$v];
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
            $t[$v] = $transp[$op[0]];
	    	push @{$e[$v]}, ['patch_change', $totaltime, $v, $patchmap[$op[0]]]
	    	  if $patchmap[$op[0]] >= 0;
		  } elsif ($cmd == 0xe1) {
	  		# pan
	  		$pan[$v] = $op[0] & 0x1f;  # bits 7 and 6: invert left, right
	  		push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
	  						 &pan_cc($pan[$v])];
		  } elsif ($cmd == 0xe2) {
	  		# pan fade - $op0 = duration, $op1 = target
	  		$panfade[$v] = &fade($pan[$v], @op);
          } elsif ($cmd == 0xe5 || $cmd == 0xe6) {
          	# master volume, master volume fade
          	if ($cmd == 0xe5) {
          	  $mvolume = $op[0];
          	} else {
          	  $mvolfade = &fade($mvolume, @op);
          	}
          	push @{$e[$_]}, ['control_change', $totaltime, $channel[$_], 7,
          			int ($volume[$_] * $mvolume / 512)]
          	  foreach (grep { $vused[$_] } 0..7);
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
  foreach my $note (grep { $_->[0] eq 'note' } map { @$_ } @e) {
    $note->[2] = $totaltime - $note->[1] if $note->[1] + $note->[2] > $totaltime;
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
                         $songtitles[$song], 48, $cevents, \@e,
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

sub readrom {
  my ($src) = @_;
  my ($buf);
  my $mem = "\0" x 65536;

  seek ROM, &s2o($src), 0;
  for (;;) {
  	read ROM, $buf, 4;
  	my ($len, $addr) = unpack "v2", $buf;
  	last unless $len;
  	read ROM, $buf, $len;
  	substr($mem, $addr, $len) = $buf;
  }
  return $mem;
}
