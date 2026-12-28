#!/usr/bin/perl

# cab - 19 August, 2001

use MIDI;
use FindBin;
use lib "$FindBin::Bin/..";
use NspcScore;

# Checked against the game's own driver with tools/nspc_driver_check.py

# microseconds per quarter note at tempo 1: a 2 ms timer, 256 / tempo timer
# periods per tick, 48 ticks per quarter note
$tempo_factor = 2_000 * 256 * 48;

%songtitles = ('A' => [
				'Title', 'Main Map', 'Yoshi Island', 'Vanilla Dome',
				'Star Road', 'Forest of Illusion', 'Valley of Bowser',
				'Bowser Valley Entrance', 'Special'
			   ], 'B' => [
				'SMWorld 2', 'SMWorld', 'Water', 'Bowser', 'Koopa Kid',
				'Cave', 'Haunted House', 'Castle', 'Death',
				'Game Over', 'Koopa Kid Defeated', 'Level Complete',
				'Invincibility', 'P Block', '0E', '0F',
				'10', 'Bonus Game', 'Story', 'Bonus Game End',
				'Destroy Castle', 'Bowser', '16', '17',	'Bowser 2',
				'Bowser 2', '1A', 'Mario and Princess', '1C'
			   ], 'C' => [
			    ('') x 8,  # the same songs as 08-0B
				'Credits 1', 'Credits 2', 'Credits 3', 'Credits 4'
			   ]);

@optext = ("Set patch", "Pan", "Pan fade", "undef", "de",
           "df", "Master volume", "Master vol fade", "Tempo", "Tempo fade",
           "Transpose (global)", "e5", "e6", "e7", "e8",
           "Call Subroutine", "ea", "eb", "ec", "undef", "Portamento", 
           "Echo vbits/volume", "Echo off",
           "Echo delay, feedback, filter", "Echo volume fade");

@notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B");

@patchmap = ( 73, 50, 72, 12, 62, 25, 63, 114, # 00-07
              33, 3, 0, 50, 115, 0, 0, 0, # 08-0F
              0, 0, 50, 0, -42, -44, -60, -76, # 10-17 (13 and up are Perc)
              0, -61, 0, 0, 0, 0, 0, 0, # 18-1F
              0, 0, 0);               # 20-22

# semitones from the note in the song data to the sound
@transp   = ( 12, 0, 0, 12, 0, 0, 0, 0, # 00-07
              0, -5, 0, 0, -12, 0, 0, 0, # 08-0F
              0, 0, 0, 0, 0, 0, 0, 0, # 10-17
              0, 0, 0, 0, 0, 0, 0, 0, # 18-1F
              0, 0, 0);               # 20-22

if (@ARGV) {
  foreach (@ARGV) {
  	$bank = substr $_, 0, 1, "";
    $dosong{uc $bank}[hex $_] = 1;
  }
} else {
  @{$dosong{A}} = (1) x 9;
  @{$dosong{B}} = (1) x 0x1d;
  @{$dosong{C}} = ((0) x 8, (1) x 4);
}  

open ROM, "< mario.smc" or die;
binmode ROM;

# spc data start addr
$spcdata = &readrom(0x0e8000);
$songdata{A} = &readrom(0xe98b1);
$songdata{B} = &readrom(0xeaed6);
$songdata{C} = &readrom(0x3e400);

# tables from spc code
@oplen     = unpack "C*", substr($spcdata, 0x0fc2 - 0x500, 0x1d);
@durpcttbl = unpack "C*", substr($spcdata, 0x1268 - 0x500, 8);
@voltbl    = unpack "C*", substr($spcdata, 0x1270 - 0x500, 0x10);
@pantbl    = unpack "C*", substr($spcdata, 0x1280 - 0x500, 0x15);

SONGBANK:
foreach $songbank ('A', 'B', 'C') {
SONG:
for ($song = 0, $numdone = 0; $song < @{$dosong{$songbank}}; $song++) {
  next unless $dosong{$songbank}[$song];

  printf STDERR "%s%02x ", $songbank, $song;
  print STDERR "\n" if ++$numdone % 16 == 0;

  my (@out);
  open OUT, sprintf("> txt/%s%02X - %s",
  					$songbank, $song, $songtitles{$songbank}[$song]);
  printf OUT "Song %s%02x - %s:\n", 
  		$songbank, $song, $songtitles{$songbank}[$song];

  my $songbase = unpack "v", substr($songdata{$songbank}, $song * 2, 2);

  # finally, a place for a closure.  lisp class was fun AND useful.
  my $readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format,
                         substr($songdata{$songbank}, $start - 0x1360, $len);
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
  my $tempo = 0x36;
  push @{$cevents},
       ['set_tempo', 0, int($tempo_factor / int $tempo)];

  my @dur;
  my @durpct;
  my @volume = (0xff) x 8;
  my @velocity;
  my @inst;
  my @pan = (0xa) x 8;
  my (@volfade, @panfade, $mvolfade, $tempofade);
  my @channel = (0,1,2,3,4,5,6,7);
  my @held;  # the note that sounds, its line in the listing
  my @keyoff;  # when the driver ends it
  my @drums;  # drum notes of this tick
  my @t;  # transpose (from patch settings)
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
    push @{$e[$v]}, ['patch_change', 0, $v, $patchmap[0]];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 7,
          int ($volume[$v] * $mvolume / 512)];
    push @{$e[$v]}, ['control_change', 0, $channel[$v], 10, &pan_cc($pan[$v])];
    $t[$v] = $transp[0];
  }
  # Drums share one channel, so their volume goes into the velocity
  push @{$cevents}, ['control_change', 0, 9, 7, 127];

  # a new note ends the one that sounds
  my $hold = sub { my ($v) = @_;
                   $held[$v][0][2] = $totaltime - $held[$v][0][1] if $held[$v];
                   $held[$v] = [$e[$v][-1], \$out[$v][-1]];
                 };
  # is the next note command a tie?  (10B2; a return doesn't count)
  my $tied = sub { my ($p) = @_;
                   for (;;) {
                     my $cmd = &$readsong("C", $p, 1) || return 0;
                     while ($cmd < 0x80) {
                       $cmd = &$readsong("C", ++$p, 1);
                     }
                     return $cmd == 0xc6 if $cmd < 0xda;
                     $p += $oplen[$cmd - 0xda];
                   }
                 };

  my @vtbltime;  # when each pattern starts

  VTBL:
  for ($vtblnum = 0; $vtblnum < @vtbls; $vtblnum++) {
    $vtbltime[$vtblnum] = $totaltime;
    my @vtbl = @{$vtbls[$vtblnum]};
    my @p = @vtbl;
    my @nexttime = (1) x 8;
    # A note that the end of the pattern cut off sounds until its voice has
    # another note or rest
    @keyoff = ();
    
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
            $durpct[$v] = $durpcttbl[($op1 >> 4) & 0x7];
            $velocity[$v] = int($voltbl[$op1 & 0xf] * 2/3);
            $cmd = &$readsong("C", $p[$v]++, 1);
            $$out .= sprintf "%02X ", $cmd;
            $opcount++;
          } else {
            $cmd = $op1;
          }
        }
        if ($cmd < 0xda) {
          # note
          $$out .= "   " x (4-$opcount) . "  ";
          my $notedesc;
          
          my $notedur = int($dur[$v] * $durpct[$v] / 256);
          $notedur = $dur[$v] - 2 if $notedur > $dur[$v] - 2;
          $notedur = 1 if $notedur < 1;
          
          if ($cmd == 0xc6) {
          	# tie
            $notedesc = "Tie";
            $held[$v][0][6] += $dur[$v] if $held[$v];
          } elsif ($cmd >= 0xc7 && $cmd < 0xd0) {
          	# rest
          	$notedesc = "Rest";
          } elsif ($cmd < 0xd0) {	
          	# note
            $cmd &= 0x7f;
            my ($octave, $note) = (int($cmd/0xc), $cmd % 0xc);
            my $mnote = 12 * ($octave + 2) + $note + $t[$v] + $transpose;
            push @{$e[$v]}, ['note', $totaltime, $notedur, $channel[$v],
            	 $mnote, $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            $notedesc = sprintf "Note %-3s (%02X)",
            				 $notes[$note] . ($octave + 2), $mnote;
          } else {
            # percussion note
            push @{$e[$v]}, ['note', $totaltime, $notedur, 9,
            	 -$patchmap[$cmd-0xd0+0x13], $velocity[$v], $dur[$v], $inst[$v]];
            &$hold($v);
            push @drums, [$v, $e[$v][-1]];
            $notedesc = sprintf "Perc %02X", $cmd;
          }
          $nexttime[$v] = $dur[$v];
          # The driver looks ahead: a tie that follows keeps the note
          $keyoff[$v] = &$tied($p[$v]) ? undef : $totaltime + $notedur;
          $$out .= sprintf "%-15s Dur %02X (%02X)",
          					$notedesc, $dur[$v], $notedur;
        } else {
          # command
          my $oplen = $cmd == 0x100 ? 0 : $oplen[$cmd - 0xda] - 1;
          my (@op) = &$readsong("C*", $p[$v], $oplen);
          $p[$v] += $oplen;
          $$out .= join("", map { sprintf "%02X ", $_ } @op);
		  $$out .= "   " x (4-$oplen) . "  "
		  				 . ($cmd == 0x100 ? "End repeat/return"
		  				 	 : $optext[$cmd - 0xda]);

          if ($cmd == 0xda) {
            # set patch
            $inst[$v] = $op[0];
            my $inst = $patchmap[$op[0]];
            $t[$v] = $transp[$op[0]];
	    	push @{$e[$v]}, ['patch_change', $totaltime, $v, $inst];
          } elsif ($cmd == 0xe2) {
            # tempo; the driver adds with the carry set (0E14)
            $tempo = $op[0] + 1;
            push @{$cevents},
	          ['set_tempo', $totaltime, int($tempo_factor / int $tempo)];
          } elsif ($cmd == 0xe3) {
            # tempo fade
            $tempofade = &fade($tempo, $op[0], $op[1] + 1);
          } elsif ($cmd == 0xe0 || $cmd == 0xe1) {
          	# master volume, master volume fade
          	if ($cmd == 0xe0) {
          	  $mvolume = $op[0];
          	} else {
          	  $mvolfade = &fade($mvolume, @op);
          	}
          	push @{$e[$_]}, ['control_change', $totaltime, $channel[$_], 7,
          			int ($volume[$_] * $mvolume / 512)]
          	  foreach (grep { $vused[$_] } 0..7);
      	  } elsif ($cmd == 0xe7) {
			# volume
			$volume[$v] = $op[0];
          	push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 7,
          			int ($volume[$v] * $mvolume / 512)];
          } elsif ($cmd == 0xe8) {
          	# volume fade
          	$volfade[$v] = &fade($volume[$v], @op);
		  } elsif ($cmd == 0xdb) {
	  		# pan
	  		$pan[$v] = $op[0] & 0x1f;  # bits 7 and 6: invert left, right
	  		push @{$e[$v]}, ['control_change', $totaltime, $channel[$v], 10,
	  						 &pan_cc($pan[$v])];
		  } elsif ($cmd == 0xdc) {
	  		# pan fade - $op0 = duration, $op1 = target
	  		$panfade[$v] = &fade($pan[$v], @op);
		  } elsif ($cmd == 0xe4) {
		  	# transpose (global)
		  	$transpose = unpack "c", pack "C", $op[0];
          #} elsif ($cmd == 0xe5) {
          #  $rptaddr[$v] = $p[$v];
          #  $rptcount[$v] = 0;
          #} elsif ($cmd == 0xe6) {
          #  if (++$rptcount[$v] == $op[0]) {
          #    # done.
          #    #$rptaddr[$v] = 0;
          #    $rptcount[$v] = 0;
          #  } else {
          #    $p[$v] = $rptaddr;
          #  }
          } elsif ($cmd == 0xe9) {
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
  $opus->write_to_file(sprintf "mid/%s%02X - %s.mid",
  						 $songbank, $song, $songtitles{$songbank}[$song]);
  $vtbltime[@vtbls] = $totaltime;
  NspcScore::write_score(sprintf("%s%02X - %s", $songbank, $song, $songtitles{$songbank}[$song]),
                         $songtitles{$songbank}[$song], 48, $cevents, \@e,
                         @loop ? [map { $vtbltime[$_] } @loop] : undef);
} # foreach song
} # foreach bank

print STDERR "\n";
close ROM;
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

  seek ROM, &s2o($src), 0;
  read ROM, $buf, 4;
  my ($len, $addr) = unpack "v2", $buf;
  read ROM, $buf, $len;  # might get a couple extra, no biggie
  return $buf;
}
