#!/usr/bin/perl

# ccmus.pl - extract music sequence from chrono cross( PSX) 
# cab 2017-05-20
# with help from zoopd

use Compress::Zlib;
use MIDI;
use Data::Dumper;
use FindBin;
use lib "$FindBin::Bin/../../lib";

@notes = ("C ", "C#", "D ", "D#", "E ", "F ", "F#",
          "G ", "G#", "A ", "A#", "B ");

%optext = (0xA0 => 'Halt', 0xA1 => 'Program Change', 
		0xA2 => 'Utility Duration', 0xA3 => 'Set Track Vol', 
	   0xA5 => 'Set Octave', 0xA6 => 'Inc Octave', 0xA7 => 'Dec Octave',
	   0xA8 => 'Set Expression', 0xA9 => 'Expression Fade',
	   0xAA => 'Set Pan', 0xAB => 'Pan Fade',
	   0xAD => 'Set Attack', 0xAE => 'Set Decay',
	   0xAF => 'Set Sustain Level', 0xB0 => 'Set Decay and SusLvl',
	   0xB1 => 'Set Sustain Rate', 0xB2 => 'Set Release',
	   0xB3 => 'Reset ADSR',
	   0xB4 => 'Vibrato On', 0xB5 => 'Vibrato Depth', 0xB6 => 'Vibrato Off',
	   0xB7 => 'Set Attack Mode',
	   0xB8 => 'Tremolo On', 0xB9 => 'Tremolo Depth', 0xBA => 'Tremolo Off',
	   0xBB => 'Set Sustain Rate Mode',
	   0xBC => 'Ping-pong On', 0xBD => 'Ping-pong Depth', 0xBE => 'Ping-pong Off',
	   0xBF => 'Set Release Mode',
	   0xC0 => 'trance(?) absolute', 0xC1 => 'trance(?) relative',
	   0xC2 => 'Reverb On', 0xC3 => 'Reverb Off',
	   0xC4 => 'Noise On', 0xC5 => 'Noise Off',
	   0xC6 => 'FM On', 0xC7 => 'FM Off',
	   0xC8 => 'Begin Repeat', 0xC9 => 'End Repeat', 0xCA => 'Repeat Always',
	   0xCC => 'Slur on', 0xCD => 'Slur off',
	   0xD4 => 'Vibrato Active', 0xD5 => 'Vibrato Inactive',
	   0xD6 => 'Tremolo Active', 0xD7 => 'Tremolo Inactive',
	   0xD8 => 'Set Pitch Bend', 0xD9 => 'Add Pitch Bend',
	   0xDD => 'Vibrato Fade', 0xDE => 'Tremolo Fade',
	   0xDF => 'Ping-pong Fade',
	   0xFF => 'Halt');

# Commands the disassembly doesn't name, but whose effect on the pitch is known (docs/akao-psx-opcodes.md)
%usage_known = map { $_ => 1 } 0xA4, 0xCB, 0xCD, 0xD0, 0xD1, 0xDA .. 0xDC, 0xE1, 0xE2, 0xE4 .. 0xE6;

%feoptext = (0x00 => 'Set Tempo', 0x01 => 'Tempo Fade',
	     0x02 => 'Set Reverb Vol', 0x03 => 'Reverb Vol Fade',
	     0x04 => 'Perc Mode On', 0x05 => 'Perc Mode Off',
	     0x06 => 'Goto Relative', 0x07 => 'Branch if vblk+6c >= op1',
	     0x08 => 'Goto if arg == rptcount',
	     0x09 => 'Goto if arg == rptcount w/pop',
	     0x0e => 'Call Sub', 0x0f => 'Return From Sub',
	     0x10 => 'Set NextAvailPV', 0x11 => 'Clear NextAvailPV',
		 0x12 => 'Track Vol Fade',
	     0x14 => 'Program Change', 0x15 => 'Time Signature',
		 0x16 => 'Measure #');

#@durtbl = &getpsx("v*", 0x8006b5bc, 0xb * 2);
#print OUT "Duration table: ", join(" ", map {sprintf "%02x", $_} @durtbl), "\n";
@durtbl = (0xC0, 0x60, 0x30, 0x18, 0x0C, 0x06,
		   0x03, 0x20, 0x10, 0x08, 0x04);

#@oplen  = &getpsx("C*", 0x8006b53c, 0x60);
@oplen = (0,2,2,2,3,2,1,1,
		  2,3,2,3,2,2,2,2,
		  3,2,2,1,4,2,1,2,
		  4,2,1,2,3,2,1,2,
		  2,2,1,1,1,1,1,1,
		  1,0,0,0,1,0,2,2,
		  1,0,2,2,1,1,1,1,
		  2,2,2,0,2,3,3,3,
		  1,2,1,0,3,3,3,0);

$oplen[0xA0-0xA0] = 1;  # override: halt
$oplen[0xC9-0xA0] = 2;  # override: end repeat
$oplen[0xCA-0xA0] = 1;  # override: repeat always
$oplen[0xCB-0xA0] = 1;
$oplen[0xCD-0xA0] = 1;  # override: nop
$oplen[0xE3-0xA0] = 1;  # override: halt
$oplen[0xE3-0xA0] = 1;  # override: halt
$oplen[0xE7-0xA0] = 1;  # override: halt
$oplen[0xE8-0xA0] = 1;  # override: halt
$oplen[0xE9-0xA0] = 1;  # override: halt
$oplen[0xEA-0xA0] = 1;  # override: halt
$oplen[0xEB-0xA0] = 1;  # override: halt
$oplen[0xEC-0xA0] = 1;  # override: halt
$oplen[0xED-0xA0] = 1;  # override: halt
$oplen[0xEE-0xA0] = 1;  # override: halt
$oplen[0xEF-0xA0] = 1;  # override: halt
$oplen[0xFF-0xA0] = 1;  # override: halt

#print OUT "oplen table: ", join(" ", @oplen), "\n";

#@opFElen = &getpsx("C*", 0x8006b59c, 0x20);
@opFElen = (3,4,3,4,1,1,0,0,
			0,0,2,2,0,0,0,0,
			2,1,3,1,2,3,3,0,
			0,4,1,1,2,1,1,0);   
$opFElen[0x06] = 3;
$opFElen[0x07] = 4;
$opFElen[0x0e] = 3;
$opFElen[0x0f] = 1;
#print OUT "oplen FE table: ", join(" ", @opFElen), "\n";

print OUT "\n";

$tempo_factor = 13_107_200_000;  # timer2 period .2362us * 96 ticks * 65536

$textmode = 0;
$instrument_usage_path = undef;

while (@ARGV && $ARGV[0] =~ /^-/) {
  if ($ARGV[0] eq '-t') {
    # text mode
    $textmode = 1;
    shift @ARGV;
  } elsif ($ARGV[0] eq '--instrument-usage') {
    shift @ARGV;
    die "--instrument-usage requires a path\n" unless @ARGV;
    $instrument_usage_path = shift @ARGV;
  } else {
    (my $arg = $ARGV[0]) =~ s/^-//;
    die "Unknown argument $arg\n";
  }
}

if (defined $instrument_usage_path) {
  require InstrumentUsage;
}

require 'titles.pl';

@fnames = <akao/*.bin>;
if (@ARGV) {
  @fnames = grep { my $x = $_; grep { $x =~ /$_-[0-9a-f]+.bin/ } @ARGV } @fnames;
}

my @usage_records;

foreach $fname (sort @fnames) {
  print STDERR "$fname\n";
  $oname = $fname;
  $oname =~ s/bin$/txt/g;
  $oname =~ s/([0-9a-f]{2})-[0-9a-f]+\./$1 $titles[hex($1)]./;
  #$oname =~ s/([0-9a-f]{2})-[0-9a-f]+\./$1./;
  $oname =~ s/ \././g;
  $mname = $oname;
  $mname =~ s/txt$/mid/g;
  printf STDERR "%s\n", $textmode ? $oname : $mname;

  open IN, "<:raw", $fname or warn, next;
  if ($textmode) {
    open OUT, "> $oname" or warn, next;
  }
  read IN, $buf, 0x20;

  my $usage_capture;
  if (defined $instrument_usage_path) {
    # Raw identity is retained here; the Python binding adapter joins sequence
    # instrument/percussion tables to the explicitly associated sample set.
    $usage_capture = InstrumentUsage->new(
      source => {
        platform => 'Sony PlayStation',
        game_or_module => 'Chrono Cross',
        driver => 'AKAO',
        source_files => [{path => $fname}],
      },
      timebase => 48,
    );
  }

  undef %unhandled;
  undef %unhandledFE;

  my ($magic, $id, $len, @unk) = unpack "A4v2C24", $buf;
  read IN, $buf, $len;
  close IN;

  printf OUT "Magic:   %s\n", $magic;
  printf OUT "ID:      %02x\n", $id;
  printf OUT "Length:  %04x\n", $len;
  printf OUT "Unknown: %s\n", join(" ", map {sprintf "%02x", $_} @unk);

  print OUT "\n";

@patchmap = ();
@transpose = ();
@percmap = (50) x 12;

  $vmask = &getpsx("V", 0, 4);
  @vmask = split //, &getpsx("b32", 0, 4);
  $vcount = &getpsx("%b32", 0, 4);

  printf OUT "Voice mask:  %08x\n", $vmask;
  print  OUT "Voice mask bits: ", join(",",@vmask), "\n";
  printf OUT "Voice count: %d\n", $vcount;
  print OUT "\n";

  my ($patchdata, $percdata) = &getpsx("V2", 0x10, 8);
  printf OUT "Patch      data offset: %8x\n", $patchdata;
  printf OUT "Percussion data offset: %8x\n", $percdata;
  print OUT "\n";

  my (@vptroffs, @vptrs);
  for ($v = 0, $vp = 0x20; $v < 32; $v++) {
    if ($vmask[$v]) {
      $vptroffs[$v] = &getpsx("v", $vp, 2);
      $vptrs[$v] = $vptroffs[$v] + $vp;
	  printf OUT "Voice %02x ", $v;
      printf OUT "\@ %04x (%04x)\n", $vptrs[$v], $vptroffs[$v];
      $vp += 2;
    } else {
      #print OUT "not used\n";
    }
  }

  print OUT "\n";

  my $opus = new MIDI::Opus {'format' => 1, 'ticks' => 48};
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my $cevents = [];

  my $maxtime = 0;
  my $maxvoice = -1;
  my $vchan = 0;

VOICE:
  for ($v = 0, $vp = 4; $v < 32; $v++, $vchan = ($vchan + ($vchan == 8 ? 2 : 1)) % 16) {
    next unless $vmask[$v];

    my $track = new MIDI::Track;
    
    my $totaltime = 0;
    my $master_rpt = 1;
    
    my $tempo = 255;
    my $balance = 0x80;
    my $velocity = 100;
	my $expression = 0;
    my $octave = 4;
    my $durmult = 0;
    my $perckey = 0;   # key to use for percussion
    my $event_index = 0;
    my $usage_transpose = 0;
    my ($usage_vibrato, $usage_noise, $usage_pitchmod, $usage_unresolved) = (0) x 4;
    # Detune, a slide for the next note only (A4), portamento and random pitch
    my ($usage_detune, $usage_slide, $usage_portamento, $usage_random) = (0) x 4;
    my $usage_loaded_patch;  # The sample the voice loaded last, which it keeps after FE05
    my $usage_drum = 0;
    $usage_capture->begin_track(sequence_id => $id, track_id => $v)
      if $usage_capture;

    my $rpt = 0;
    my (@rptcnt, @rptpos, @rptcur);
    my $e = []; # track events
    push @$e, ['track_name', 0, "Voice $v"];
    push @$e, ['control_change', 0, $vchan, 0, 0]; # bank 0
    
    printf OUT "Voice %02x:\n", $v;
	# A voice ends at the next voice or table in the file, or at the end of the file
	my ($next_vptr) = sort { $a <=> $b } grep { $_ > $vptrs[$v] } grep(defined, @vptrs),
		($patchdata ? 0x10 + $patchdata : ()), ($percdata ? 0x14 + $percdata : ()), $len;
    for ($p = $vptrs[$v]; $p && $p < $next_vptr; ) {
		my $event_offset = $p;
		$cmd = &getpsx("C", $p++, 1);
		my $this_event_index = $event_index++;
		printf OUT "  %08x:  %02X ", $p-1, $cmd;
		if ($cmd < 0xA0 || ($cmd >= 0xF0 && $cmd <= 0xFD)) {
		# note/tie/rest
			my ($notenum, $dur);
			if ($cmd < 0xA0) {
			  $notenum = int($cmd / 0xb);
			  $dur = $durtbl[$cmd % 0xb];
			  print OUT "            ";
			} else {
				  my ($op1) = &getpsx("C", $p++, 1);
			  $notenum = $cmd - 0xF0;
			  $dur = $op1;
			  printf OUT "%02X          ", $op1;
			}
			if ($notenum < 12) {
				printf OUT "Note %s (%02d) ", $notes[$notenum], $notenum;
				my $mnote = 12 * ($octave + $t) + $notenum;
				my $channel = $vchan;
				if ($perckey) {
				# substitute percussion key on chan 10
				$channel = 9;  # 10 zero-based
				$mnote = $perckey;
				}
				push @$e, ['note', $totaltime,
							 $dur - 2,
							 $channel, $mnote, $velocity];
				$usage_capture->note(
					sequence_id => $id, track_id => $v,
					raw_sequence_note => 12 * $octave + $notenum,
					octave_state => $octave, time => $totaltime, duration => $dur,
                    track_transpose_semitones => $usage_transpose,
                    track_detune_cents => _usage_detune_cents($usage_detune),
                    pitch_context_complete => !($usage_vibrato || $usage_noise || $usage_pitchmod || $usage_slide
                        || $usage_portamento || $usage_random || $usage_unresolved || $usage_drum),
					event_index => $this_event_index,
					offset => $event_offset + 0x20,
				) if $usage_capture;
				$usage_slide = 0;
				if ($usage_capture && $usage_drum) {
				  # A drum note loads the sample named first in its table entry (80053498)
				  my $art = &getpsx("C", 0x14 + $percdata + 8 * (12 * $octave + $notenum), 1);
				  $usage_loaded_patch = _usage_articulation($id, $v, $art);
				}

			} elsif ($notenum == 12) {
				print OUT "Tie          ";
				my ($last_ev) = grep {$_->[0] eq 'note'}
						 reverse @$e;
				$last_ev->[2] += $dur;
				$usage_capture->tie(
					sequence_id => $id, track_id => $v, duration => $dur,
				) if $usage_capture;
				$usage_slide = 0;
			} else {
				$usage_portamento = 0;  # 8005397C
				print OUT "Rest         ";
			}
			printf OUT "Dur %02X\n", $dur;
			$totaltime += $dur;
		} elsif ($cmd == 0xFE) {
			my $op1 = &getpsx("C", $p++, 1);
			printf OUT "%02X ", $op1;
			my ($op, @op);
			my $oplen = $opFElen[$op1];
			if ($oplen > 0) {
				if ($oplen > 1) {
					@op = &getpsx("C*", $p, $oplen - 1);
					$p += $oplen - 1;
				}
				print OUT join(" ", (map { sprintf "%02X", $_ } @op), "   " x (3 - @op));
				print OUT $feoptext{$op1};
			} else {
				#die sprintf "unhandled opcode FE %02X", $op1;
				$unhandledFE{$op1} = 1;
			}
 
			if ($op1 == 0x00) {
			  # tempo
			  $tempo = ($op[1] << 8) + $op[0];
			  printf OUT " ~%d bpm", $tempo / 218;
			  push @{$cevents},
				  ['set_tempo', $totaltime, int($tempo_factor / $tempo)];	  
			} elsif ($op1 == 0x06) {
				# goto
				$p = 0;
				print OUT "\n"; 
				next;
			} elsif ($op1 == 0x15) {
				# time sig
				# work around bogus 0/0 time sigs
				my $d = $op[0] != 0 ? 0xC0/$op[0] : 0;
				printf OUT " (%d/%d)", $op[1], $d;
				# midi wants log base 2 of denominator
				# lazy mode: only care about a few values, make a map
				my (%denom) = (2 => 1, 4 => 2, 8 => 3, 16 => 4, 32 => 5);
				# numerator, denominator, metronome clicks, 32nds/qtr
				push @$cevents, ['time_signature', $totaltime,
					$op[1], $denom{$d}, 24, 8] if $d;
			} elsif ($op1 == 0x16) {
				# measure number
				printf OUT "%d", ($op[1] << 8) + $op[0];
			}
            if ($usage_capture && $op1 == 0x04) {
                $usage_drum = 1;
                $usage_capture->select_patch(
                    sequence_id => $id, track_id => $v,
                    source_instrument_id => "sequence-$id:drumkit",
                    offset => $event_offset + 0x20,
                );
                $usage_capture->forget_effects(sequence_id => $id, track_id => $v, semantic => 'envelope_change');
                $usage_capture->effect(
                    sequence_id => $id, track_id => $v, raw_opcode => '0xFE04',
                    raw_operands => \@op, semantic => 'other', normalized => {percussion_mode => 1},
                    context_key => 'percussion_mode', time => $totaltime,
                    event_index => $this_event_index, offset => $event_offset + 0x20,
                );
            } elsif ($usage_capture && $op1 == 0x05) {
                $usage_drum = 0;
                # The driver only clears the drum flag (80055724)
                if ($usage_loaded_patch) {
                    $usage_capture->select_patch(%$usage_loaded_patch, offset => $event_offset + 0x20);
                } else {
                    $usage_capture->clear_patch(sequence_id => $id, track_id => $v);
                }
                $usage_capture->effect(
                    sequence_id => $id, track_id => $v, raw_opcode => '0xFE05',
                    raw_operands => \@op, semantic => 'other', normalized => {percussion_mode => 0},
                    context_key => 'percussion_mode', time => $totaltime,
                    event_index => $this_event_index, offset => $event_offset + 0x20,
                );
            }
			if ($usage_capture && $op1 == 0x14 && @op) {
				# CC exposes the patch-table slot but this decoder does not resolve the
				# patchdata table, so keep the ID sequence-scoped and raw.
				my $source_instrument_id = "sequence-$id:patch-slot-$op[0]";
                $usage_loaded_patch = undef;  # Depends on the next note's key
                $usage_drum = 0;  # Every patch change ends drum mode (80054728)
				$usage_capture->select_patch(
					sequence_id => $id, track_id => $v,
					source_instrument_id => $source_instrument_id,
					source_patch_command => $op[0], song_local_slot => $op[0],
					offset => $event_offset + 0x20,
				);
				$usage_capture->forget_effects(sequence_id => $id, track_id => $v, semantic => 'envelope_change');
				$usage_capture->effect(
					sequence_id => $id, track_id => $v,
					raw_opcode => sprintf("0xFE%02X", $op1),
					raw_operands => \@op, semantic => 'other',
					normalized => {source_patch_command => $op[0]},
					time => $totaltime, event_index => $this_event_index,
					offset => $event_offset + 0x20,
				);
			} elsif ($usage_capture) {
				# Jumps set by the game and calls are not followed here. No song uses them
				$usage_unresolved = 1 if $op1 == 0x07 || $op1 == 0x0E || $op1 == 0x0F;
				my $semantic = _usage_effect_semantic(0xFE00 | $op1);
				if (defined $semantic) {
					$usage_capture->effect(
						sequence_id => $id, track_id => $v,
						raw_opcode => sprintf("0xFE%02X", $op1),
						raw_operands => \@op, semantic => $semantic,
						normalized => {}, time => $totaltime,
						event_index => $this_event_index,
						offset => $event_offset + 0x20,
					);
				}
			}
			print OUT "\n"; 
		} else {
			my @op;
			my $oplen = $oplen[$cmd - 0xA0];
			if ($oplen > 0) {
				if ($oplen > 1) {
					@op = &getpsx("C*", $p, $oplen - 1);
					$p += $oplen - 1;
				}
				print OUT join(" ", (map { sprintf "%02X", $_ } @op), "   " x (4 - @op));
				print OUT $optext{$cmd};
			} else {
				#die sprintf "unhandled opcode %02X", $cmd;
				$unhandled{$cmd} = 1;
			} 
			print OUT "\n";
			if ($cmd == 0xA5) {
			  # set octave
			  $octave = $op[0];
			} elsif ($cmd == 0xA6) {
			  # inc octave
			  $octave++;
			} elsif ($cmd == 0xA7) {
			  # dec octave
			  $octave--;
			} elsif ($cmd == 0xA8) {
			  # set velocity
			  $velocity = $op[0];
			} elsif ($cmd == 0xAA) {
			  # set pan
			  $balance = $op[0];
			} elsif ($usage_capture && $cmd == 0xA1 && @op) {
			  # A1 selects an individual articulation, unlike FE14's key-split slot.
			  # Keep it sequence-scoped until the associated sample set is joined.
			  $usage_loaded_patch = _usage_articulation($id, $v, $op[0]);
			  $usage_drum = 0;  # Every patch change ends drum mode (80054610)
			  $usage_capture->select_patch(%$usage_loaded_patch, offset => $event_offset + 0x20);
			  $usage_capture->forget_effects(sequence_id => $id, track_id => $v, semantic => 'envelope_change');
			  $usage_capture->effect(
				sequence_id => $id, track_id => $v,
				raw_opcode => sprintf("0x%02X", $cmd),
				raw_operands => \@op, semantic => 'other',
				normalized => {source_patch_command => $op[0]},
				time => $totaltime, event_index => $this_event_index,
				offset => $event_offset + 0x20,
			  );
			} elsif ($cmd == 0xC8) {
			  # begin repeat
			  $rptcur[++$rpt] = 0;
			  $rptpos[$rpt] = $p;
			} elsif ($cmd == 0xC9) {
			  # end repeat
			  if ($textmode || ++$rptcur[$rpt] == $op[0]) {
				# all done
				$rpt--;
			  } else {
				# do again
				$p = $rptpos[$rpt];
				next;
			  }
			} elsif ($cmd == 0xCA) {
			  # repeat always
			}
			if ($usage_capture) {
                if (($cmd == 0xC0 || $cmd == 0xC1) && @op) {
                    my $signed = unpack('c', pack('C', $op[0]));
                    $usage_transpose = $cmd == 0xC0 ? $signed : $usage_transpose + $signed;
                    $usage_unresolved = 1 if $usage_transpose < -128 || $usage_transpose > 127;
                }
                $usage_vibrato = 1 if $cmd == 0xB4 || $cmd == 0xD4 || $cmd == 0xDD;
                $usage_vibrato = 0 if $cmd == 0xB6 || $cmd == 0xD5;
                $usage_noise = 1 if $cmd == 0xC4;
                $usage_noise = 0 if $cmd == 0xC5;
                $usage_pitchmod = 1 if $cmd == 0xC6;
                $usage_pitchmod = 0 if $cmd == 0xC7;
                $usage_vibrato = $usage_noise = $usage_pitchmod = $usage_portamento = 0 if $cmd == 0xCB;  # 800558D4
                $usage_detune = unpack('c', pack('C', $op[0])) if $cmd == 0xD8;
                $usage_detune += unpack('c', pack('C', $op[0])) if $cmd == 0xD9;
                $usage_slide = $op[1] if $cmd == 0xA4;
                $usage_portamento = 1 if $cmd == 0xDA;
                $usage_portamento = 0 if $cmd == 0xDB;
                $usage_random = $op[0] if $cmd == 0xE1;
                $usage_random = 0 if $cmd == 0xE2;
                $usage_unresolved = 1 unless $usage_known{$cmd} || $oplen > 0 && exists $optext{$cmd};
                $usage_capture->forget_effects(sequence_id => $id, track_id => $v, semantic => 'envelope_change')
                    if $cmd == 0xB3;
				my $semantic = _usage_effect_semantic($cmd);
				if (defined $semantic) {
					my %normalized;
                    if ($cmd == 0xD8 || $cmd == 0xD9) {
                        %normalized = (scope => 'track', unit => 'cent', operation => $cmd == 0xD8 ? 'set' : 'add',
                            value => _usage_detune_cents($usage_detune));
                    }
                    if (($cmd == 0xC0 || $cmd == 0xC1) && @op) {
                        %normalized = (scope => 'track', unit => 'semitone',
                            operation => $cmd == 0xC0 ? 'set' : 'add', value => $usage_transpose);
                        $normalized{delta} = unpack('c', pack('C', $op[0])) if $cmd == 0xC1;
                    }
					$usage_capture->effect(
						sequence_id => $id, track_id => $v,
						raw_opcode => sprintf("0x%02X", $cmd),
						raw_operands => \@op, semantic => $semantic,
                        context_key => _usage_context_key($cmd),
						normalized => \%normalized, time => $totaltime,
						event_index => $this_event_index,
						offset => $event_offset + 0x20,
					);
				}
			}
		}
	}
	$track->events_r(MIDI::Score::score_r_to_events_r($e));
	push @{$opus->tracks_r}, $track;
}

  print OUT "Unhandled opcodes: ",
	join(" ", map {sprintf "%02X", $_} sort {$a <=> $b} keys %unhandled), "\n"
	if keys %unhandled;
  print OUT "Unhandled FE opcodes: ",
	join("  ", map {sprintf "FE %02X", $_} sort {$a <=> $b} keys %unhandledFE), "\n"
	if keys %unhandledFE;
  close OUT;
  $ctrack->events_r(MIDI::Score::score_r_to_events_r($cevents));
  #$opus->dump({dump_tracks => 1});
  $opus->write_to_file($mname) unless $textmode;
  push @usage_records, @{$usage_capture->records()}
    if $usage_capture;
}

InstrumentUsage->write_records($instrument_usage_path, \@usage_records)
  if defined $instrument_usage_path;

sub getpsx {
  my ($format, $start, $len) = @_;

  return unpack $format,
         substr($buf, $start, $len);
}

sub _usage_articulation {
    my ($id, $v, $art) = @_;
    return {sequence_id => $id, track_id => $v,
            source_instrument_id => "sequence-$id:articulation-$art", source_patch_command => $art};
}

# The driver multiplies the pitch by the low byte of the detune (800532A0)
sub _usage_detune_cents {
    my ($detune) = @_;
    my $low = $detune & 0xFF;
    return 0 unless $low;
    return 1200 * log($low < 128 ? 1 + $low / 128 : $low / 256) / log(2);
}

sub _usage_context_key {
    my ($opcode) = @_;
    return 'vibrato' if $opcode == 0xB4 || $opcode == 0xB6 || $opcode == 0xD4 || $opcode == 0xD5;
    return 'tremolo' if $opcode == 0xB8 || $opcode == 0xBA || $opcode == 0xD6 || $opcode == 0xD7;
    return 'noise' if $opcode == 0xC4 || $opcode == 0xC5;
    return 'pitchmod' if $opcode == 0xC6 || $opcode == 0xC7;
    return 'transpose' if $opcode == 0xC0 || $opcode == 0xC1;
    return 'detune' if $opcode == 0xD8 || $opcode == 0xD9;
    return 'portamento' if $opcode == 0xDA || $opcode == 0xDB;
    return 'random_pitch' if $opcode == 0xE1 || $opcode == 0xE2;
    return $opcode;
}

sub _usage_effect_semantic {
	my ($opcode) = @_;
	return 'envelope_change' if ($opcode >= 0xAD && $opcode <= 0xB3) || $opcode == 0xB7 || $opcode == 0xBB || $opcode == 0xBF;
	return 'vibrato' if $opcode == 0xB4 || $opcode == 0xB5 || $opcode == 0xB6 ||
		$opcode == 0xD4 || $opcode == 0xD5 || $opcode == 0xDD;
	return 'tremolo' if $opcode == 0xB8 || $opcode == 0xB9 || $opcode == 0xBA ||
		$opcode == 0xD6 || $opcode == 0xD7 || $opcode == 0xDE;
	return 'detune' if $opcode == 0xD8 || $opcode == 0xD9;
	return 'pitch_bend' if $opcode == 0xA4;
	return 'portamento' if $opcode == 0xDA || $opcode == 0xDB;
	return 'other' if $opcode == 0xCB || $opcode == 0xE1 || $opcode == 0xE2;
	return 'transpose' if $opcode == 0xC0 || $opcode == 0xC1;
	return 'other' if $opcode >= 0xC2 && $opcode <= 0xC7;
	return undef;
}

sub set_controller {
	my ($events, $etime, $channel, $controller, $value) = @_;
	push @$events, ['control_change', $etime, $channel, $controller, $value];
}

sub fade {
	my ($events, $starttime, $startval, $endval, $rate, $msg, @args) =@_;
	# parameter fade
	my ($tdelta, $cb);
	my $bdelta = $endval - $startval;
	my $stepinc = $bdelta / $rate;
	for ($tdelta = 1, $cb = $startval + $stepinc;
			$tdelta < $rate; $tdelta++, $cb += $stepinc) {
		#print $starttime + $tdelta, ",", 
		#       int($startval + $stepinc * $tdelta), "\n";
		#next unless $tdelta % 8 == 0;
		push @$events, [$msg, $starttime + $tdelta, 
							@args, int($cb)];
	}
}

sub offset {
	my ($p, $offset) = @_;
	my $signed_offset = unpack "s", pack "S", $offset;
	printf STDERR "signed offset %hu (%04x) became %hd\n", $offset, $offset, $signed_offset;
	my $new_p = $p + $signed_offset;
	printf STDERR "%04x + %04x = %04x\n", $p, $offset, $new_p;
	return $new_p;
}

sub hexdump {
  my ($addr, $data, $line) = @_;
  $line ||= 16;

  for (my $p = 0; $p < length $data; $p += $line) {
    printf OUT "    %08x: ", $addr + $p;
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
